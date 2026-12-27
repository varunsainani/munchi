package pk.munchi.app.link

import android.os.Build
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject

data class Pairing(val key: ByteArray, val relay: String)

enum class LinkState { Off, Searching, LaptopAsleep, Ready }

/** Finds the laptop over the USB cable or the relay, and keeps the line open. */
class Link(private val scope: CoroutineScope) {
    val state = MutableStateFlow(LinkState.Off)
    val via = MutableStateFlow("")
    val messages = MutableSharedFlow<JSONObject>(extraBufferCapacity = 256)

    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.SECONDS)
        .pingInterval(6, TimeUnit.SECONDS)
        .build()
    private var job: Job? = null

    @Volatile private var line: Line? = null

    fun start(pairing: Pairing) {
        stop()
        job = scope.launch(Dispatchers.IO) { keepConnected(pairing) }
    }

    fun stop() {
        job?.cancel()
        line?.close()
        line = null
        state.value = LinkState.Off
    }

    fun send(message: JSONObject): Boolean = line?.send('J', message.toString().toByteArray()) ?: false

    /** False means the internet can't keep up, so the command should be dropped. */
    fun sendAudio(pcm: ByteArray): Boolean = line?.let { !it.clogged && it.send('A', pcm) } ?: false

    private suspend fun keepConnected(pairing: Pairing) {
        val room = "/r/${Secure.roomFor(pairing.key)}?role=phone"
        var wait = 500L
        while (scope.isActive) {
            state.value = LinkState.Searching
            val usb = usbIsOpen()
            if (!usb && pairing.relay.isBlank()) {
                delay(1500)
                continue
            }
            val address = if (usb) "ws://127.0.0.1:$USB_PORT$room" else pairing.relay.trimEnd('/') + room
            val current = Line(pairing.key, address, if (usb) "USB" else "Internet")
            line = current
            try {
                val watcher = scope.launch(Dispatchers.IO) { if (!usb) moveToUsbWhenPlugged(current) }
                val worked = current.waitUntilClosed()
                watcher.cancel()
                wait = if (worked) 300L else minOf(wait * 2, 8000L)
            } finally {
                current.close()
                if (line === current) line = null
            }
            state.value = LinkState.Searching
            delay(wait)
        }
    }

    private suspend fun moveToUsbWhenPlugged(current: Line) {
        while (true) {
            delay(4000)
            if (usbIsOpen()) return current.close()
        }
    }

    private suspend fun usbIsOpen(): Boolean = withContext(Dispatchers.IO) {
        runCatching { Socket().use { it.connect(InetSocketAddress("127.0.0.1", USB_PORT), 400) } }.isSuccess
    }

    private inner class Line(private val key: ByteArray, address: String, private val path: String) : WebSocketListener() {
        private val closed = Channel<Boolean>(1)
        private val nonce = Secure.newNonce()
        @Volatile private var session: Session? = null
        @Volatile private var worked = false
        private val socket: WebSocket = client.newWebSocket(Request.Builder().url(address).build(), this)

        val clogged get() = socket.queueSize() > 400_000

        fun close() {
            socket.cancel()
            closed.trySend(worked)
        }

        suspend fun waitUntilClosed(): Boolean {
            if (path == "USB") {
                // The cable can be open while Munchi is not running on the laptop.
                withTimeoutOrNull(4000) { while (session == null) delay(50) } ?: return false
            }
            return closed.receive()
        }

        fun send(kind: Char, body: ByteArray): Boolean {
            val open = session ?: return false
            synchronized(open) { return socket.send(open.seal(kind, body).toByteString()) }
        }

        private fun greet(webSocket: WebSocket) {
            webSocket.send(Secure.hello(key, Secure.PHONE, nonce).toByteString())
        }

        override fun onOpen(webSocket: WebSocket, response: Response) {
            // The relay says when the laptop is there, and that is the moment to greet it.
            // Greeting twice would start two sessions and lose what was sent in between.
            if (path == "USB") greet(webSocket)
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val peer = runCatching { JSONObject(text).optString("peer") }.getOrNull()
            if (peer == "up") greet(webSocket)
            if (peer == "down") {
                session = null
                state.value = LinkState.LaptopAsleep
            }
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            val frame = bytes.toByteArray()
            if (frame.isEmpty()) return
            if (frame[0] == Secure.HELLO) {
                val theirs = Secure.readHello(key, frame, Secure.LAPTOP) ?: return
                session = Session(key, nonce, theirs)
                worked = true
                send('J', JSONObject().put("t", "hi").put("device", Build.MODEL).put("now", System.currentTimeMillis()).toString().toByteArray())
                via.value = path
                state.value = LinkState.Ready
                return
            }
            val (kind, body) = session?.open(frame) ?: return
            if (kind == 'J') runCatching { messages.tryEmit(JSONObject(String(body))) }
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
            closed.trySend(worked)
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            closed.trySend(worked)
        }
    }

    private companion object {
        const val USB_PORT = 8737
    }
}
