package pk.munchi.app

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlin.concurrent.thread
import kotlin.math.sqrt

/** Streams the microphone as 16 kHz mono sound in 100 ms pieces. */
class Mic(private val onPiece: (ByteArray) -> Unit, private val onLevel: (Float) -> Unit, private val onLost: () -> Unit) {
    @Volatile private var running = false

    /** While the phone itself talks, it must not listen to its own voice. */
    @Volatile var deaf = false
    private var worker: Thread? = null

    @SuppressLint("MissingPermission") // the button asks for it first
    fun start(): Boolean {
        stop()
        val smallest = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val recorder = AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(smallest, PIECE * 8),
        )
        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            recorder.release()
            return false
        }
        recorder.startRecording()
        if (recorder.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
            recorder.release()
            return false
        }
        running = true
        worker = thread(name = "munchi-mic") {
            val piece = ByteArray(PIECE)
            try {
                while (running) {
                    val got = recorder.read(piece, 0, piece.size)
                    if (got < 0) {
                        if (running) onLost()
                        break
                    }
                    if (deaf) piece.fill(0)
                    onLevel(loudness(piece, got))
                    if (running) onPiece(piece.copyOf(got))
                }
            } finally {
                runCatching { recorder.stop() }
                recorder.release()
            }
        }
        return true
    }

    fun stop() {
        running = false
        worker?.takeIf { it != Thread.currentThread() }?.join(400)
        worker = null
    }

    companion object {
        const val RATE = 16000
        const val PIECE = RATE / 10 * 2

        fun loudness(pcm: ByteArray, size: Int): Float {
            var sum = 0.0
            for (i in 0 until size - 1 step 2) {
                val sample = ((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xff)) / 32768.0
                sum += sample * sample
            }
            return (sqrt(sum / maxOf(size / 2, 1)) * 9).toFloat().coerceIn(0f, 1f)
        }
    }
}
