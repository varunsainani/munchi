package pk.munchi.app

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test
import pk.munchi.app.link.Secure
import pk.munchi.app.link.Session

/** The fixed values come from the laptop's Python code, so both sides are proven to match. */
class SecureTest {
    private val key = ByteArray(32) { it.toByte() }
    private val phone = ByteArray(16) { (it + 1).toByte() }
    private val laptop = ByteArray(16) { (it + 100).toByte() }

    private fun bytes(hex: String) = hex.chunked(2).map { it.toInt(16).toByte() }.toByteArray()

    @Test fun roomMatchesLaptop() = assertEquals("c2d8ad8f0be23dd115470788fb756703", Secure.roomFor(key))

    @Test fun helloMatchesLaptop() {
        assertArrayEquals(bytes("01500102030405060708090a0b0c0d0e0f10b6c5a15c4a590c49c9d4e2257d1c82a0"), Secure.hello(key, 'P', phone))
        assertNotNull(Secure.readHello(key, bytes("01500102030405060708090a0b0c0d0e0f10b6c5a15c4a590c49c9d4e2257d1c82a0"), 'P'))
        assertNull(Secure.readHello(ByteArray(32), bytes("01500102030405060708090a0b0c0d0e0f10b6c5a15c4a590c49c9d4e2257d1c82a0"), 'P'))
    }

    @Test fun sealedFramesMatchLaptop() {
        val session = Session(key, phone, laptop)
        assertArrayEquals(bytes("020000000000000001fd4fc86e982b738e692f2a1a319745f094f4deca84f4"), session.seal('J', "salam".toByteArray()))
        val (kind, body) = session.open(bytes("02000000000000000151d19f542d54cfaac84a6710d693dcbbd60867892779065f1f"))!!
        assertEquals('J', kind)
        assertEquals("walaikum", String(body))
        assertNull("a frame opens only once", session.open(bytes("02000000000000000151d19f542d54cfaac84a6710d693dcbbd60867892779065f1f")))
    }

    @Test fun loudnessIsZeroForSilence() {
        assertEquals(0f, Mic.loudness(ByteArray(3200), 3200), 0f)
        assertEquals(1f, Mic.loudness(ByteArray(3200) { 0x40 }, 3200), 0f)
    }
}
