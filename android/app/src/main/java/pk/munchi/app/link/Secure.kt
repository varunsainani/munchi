package pk.munchi.app.link

import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * End to end encryption with the laptop. Must match laptop/munchi/secure.py.
 *
 *     hello   0x01 | role (P or L) | 16 byte nonce | 16 byte proof
 *     sealed  0x02 | 8 byte counter | AES-256-GCM ciphertext
 */
object Secure {
    const val HELLO: Byte = 0x01
    const val SEALED: Byte = 0x02
    const val PHONE = 'P'
    const val LAPTOP = 'L'

    fun roomFor(key: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest("munchi-room-v1".toByteArray() + key)
            .joinToString("") { "%02x".format(it) }.take(32)

    fun newNonce() = ByteArray(16).also { SecureRandom().nextBytes(it) }

    private fun proof(key: ByteArray, role: Char, nonce: ByteArray) =
        hmac(key, "munchi-hello-v1".toByteArray() + role.code.toByte() + nonce).copyOf(16)

    fun hello(key: ByteArray, role: Char, nonce: ByteArray): ByteArray =
        byteArrayOf(HELLO, role.code.toByte()) + nonce + proof(key, role, nonce)

    /** The other side's nonce, or null if it does not hold the pairing key. */
    fun readHello(key: ByteArray, frame: ByteArray, role: Char): ByteArray? {
        if (frame.size != 34 || frame[0] != HELLO || frame[1] != role.code.toByte()) return null
        val nonce = frame.copyOfRange(2, 18)
        return nonce.takeIf { MessageDigest.isEqual(frame.copyOfRange(18, 34), proof(key, role, nonce)) }
    }

    fun hmac(key: ByteArray, data: ByteArray): ByteArray =
        Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")) }.doFinal(data)

    fun hkdf(key: ByteArray, salt: ByteArray, info: ByteArray, length: Int): ByteArray {
        val seed = hmac(salt, key)
        var block = ByteArray(0)
        var out = ByteArray(0)
        var count = 1
        while (out.size < length) {
            block = hmac(seed, block + info + count++.toByte())
            out += block
        }
        return out.copyOf(length)
    }
}

class Session(key: ByteArray, phoneNonce: ByteArray, laptopNonce: ByteArray, role: Char = Secure.PHONE) {
    private val outKey: SecretKeySpec
    private val inKey: SecretKeySpec
    private var sent = 0L
    private var seen = 0L

    init {
        val keys = Secure.hkdf(key, phoneNonce + laptopNonce, "munchi-v1".toByteArray(), 64)
        val toLaptop = SecretKeySpec(keys, 0, 32, "AES")
        val toPhone = SecretKeySpec(keys, 32, 32, "AES")
        outKey = if (role == Secure.PHONE) toLaptop else toPhone
        inKey = if (role == Secure.PHONE) toPhone else toLaptop
    }

    private fun cipher(mode: Int, key: SecretKeySpec, head: ByteArray): Cipher =
        Cipher.getInstance("AES/GCM/NoPadding").apply {
            init(mode, key, GCMParameterSpec(128, ByteArray(4) + head.copyOfRange(1, 9)))
            updateAAD(head)
        }

    @Synchronized
    fun seal(kind: Char, body: ByteArray): ByteArray {
        val head = ByteBuffer.allocate(9).put(Secure.SEALED).putLong(++sent).array()
        return head + cipher(Cipher.ENCRYPT_MODE, outKey, head).doFinal(byteArrayOf(kind.code.toByte()) + body)
    }

    /** The kind and body, or null if the frame is damaged, forged or repeated. */
    @Synchronized
    fun open(frame: ByteArray): Pair<Char, ByteArray>? {
        if (frame.size < 26 || frame[0] != Secure.SEALED) return null
        val head = frame.copyOfRange(0, 9)
        val counter = ByteBuffer.wrap(head, 1, 8).long
        if (counter <= seen) return null
        val plain = try {
            cipher(Cipher.DECRYPT_MODE, inKey, head).doFinal(frame, 9, frame.size - 9)
        } catch (_: GeneralSecurityException) {
            return null
        }
        seen = counter
        return plain[0].toInt().toChar() to plain.copyOfRange(1, plain.size)
    }
}
