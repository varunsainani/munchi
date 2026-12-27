package pk.munchi.app

import android.app.Application
import android.net.Uri
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.tts.TextToSpeech
import android.util.Base64
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.util.Locale
import java.util.UUID
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import pk.munchi.app.link.LinkState
import pk.munchi.app.link.Pairing

enum class Mood { Idle, Listening, Thinking, Working, Asking, Done, Failed, Alarm }

data class Step(val number: Int, val text: String, val state: String)
data class Question(val id: Int, val text: String, val options: List<String>)
data class Card(val app: String, val to: String, val message: String, val subject: String, val state: String)
data class Table(val title: String, val rows: List<Pair<String, String>>)
data class Past(val at: Long, val heard: String, val ok: Boolean, val result: String)
data class Laptop(val name: String, val knowsVoice: Boolean, val hasBrain: Boolean, val hasWhatsApp: Boolean, val hasEmail: Boolean)

class MunchiModel(application: Application) : AndroidViewModel(application) {
    private val app = application as App
    private val link = app.link

    var paired by mutableStateOf(app.saved.pairing != null)
        private set
    var linkState by mutableStateOf(LinkState.Off)
        private set
    var via by mutableStateOf("")
        private set
    var mood by mutableStateOf(Mood.Idle)
        private set
    var words by mutableStateOf("")
        private set
    var note by mutableStateOf("")
        private set
    var question by mutableStateOf<Question?>(null)
        private set
    var card by mutableStateOf<Card?>(null)
        private set
    var table by mutableStateOf<Table?>(null)
        private set
    var laptop by mutableStateOf<Laptop?>(null)
        private set
    var level by mutableFloatStateOf(0f)
        private set
    var learned by mutableStateOf<Int?>(null) // sentences recorded so far, or null when not learning
        private set
    val steps = mutableStateListOf<Step>()
    val history = mutableStateListOf<Past>()

    var speaks by mutableStateOf(app.saved.speaks)
        private set
    var buzzes by mutableStateOf(app.saved.buzzes)
        private set

    private var resting: Job? = null
    private var unheard: Job? = null // running until the laptop confirms it is listening
    private var voice: TextToSpeech? = null
    private var voiceReady = false
    private val mic = Mic(
        onPiece = { if (!link.sendAudio(it)) viewModelScope.launch { dropCommand("The connection is too slow. Try once more.") } },
        onLevel = { level = it },
        onLost = { viewModelScope.launch { dropCommand("The microphone stopped. Is another app using it?") } },
    )

    init {
        app.saved.pairing?.let(link::start)
        viewModelScope.launch {
            link.state.collect {
                linkState = it
                if (it != LinkState.Ready && mood != Mood.Idle) lostLaptop()
            }
        }
        viewModelScope.launch { link.via.collect { via = it } }
        viewModelScope.launch { link.messages.collect { runCatching { take(it) } } }
        voice = TextToSpeech(application) { status ->
            voiceReady = status == TextToSpeech.SUCCESS
            if (voiceReady) voice?.language = Locale.US
        }
    }

    // Pairing

    fun pair(text: String?): Boolean {
        val link = runCatching { Uri.parse(text) }.getOrNull() ?: return false
        if (link.scheme != "munchi" || link.host != "pair") return false
        val key = runCatching { Base64.decode(link.getQueryParameter("k"), Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP) }.getOrNull()
        if (key?.size != 32) return false
        val relay = link.getQueryParameter("r").orEmpty()
        val testing = BuildConfig.DEBUG && relay.startsWith("ws://127.0.0.1:")
        if (relay.isNotEmpty() && !relay.startsWith("wss://") && !testing) return false
        val pairing = Pairing(key, relay)
        app.saved.pairing = pairing
        paired = true
        this.link.start(pairing)
        buzz(1)
        return true
    }

    fun unpair() {
        stopMic()
        link.stop()
        app.saved.pairing = null
        paired = false
        laptop = null
        history.clear()
        rest()
    }

    // The one big button

    fun tap() {
        when (mood) {
            Mood.Listening -> finish()
            Mood.Thinking, Mood.Working -> link.send(JSONObject().put("t", "stop"))
            Mood.Asking -> if (micOn) finish() else listen()
            else -> listen()
        }
    }

    var micOn by mutableStateOf(false)
        private set

    fun listen(learning: Boolean = false) {
        if (linkState != LinkState.Ready) {
            show(Mood.Failed, whyNotReady())
            return
        }
        voice?.stop()
        val asked = mood == Mood.Asking
        val message = command("listen")
        if (learning) message.put("mode", "learn")
        if (!link.send(message)) return
        if (!mic.start()) {
            link.send(JSONObject().put("t", "stop"))
            show(Mood.Failed, "I can't reach the microphone. Is another app using it?")
            return
        }
        ListeningService.start(app)
        micOn = true
        unheard?.cancel()
        unheard = viewModelScope.launch {
            delay(5000)
            dropCommand("That didn't reach your laptop. Tap and say it again.")
        }
        buzz(1)
        if (!asked) {
            clear()
            mood = Mood.Listening
        }
    }

    private fun finish() {
        stopMic()
        link.send(JSONObject().put("t", "done"))
        buzz(1)
        if (mood == Mood.Listening) mood = Mood.Thinking
    }

    fun cancel() {
        stopMic()
        link.send(JSONObject().put("t", "stop"))
        rest()
    }

    fun type(text: String) {
        if (text.isBlank()) return
        if (!link.send(command("text").put("text", text.trim()))) show(Mood.Failed, whyNotReady())
    }

    fun pick(option: Int) {
        val asked = question ?: return
        stopMic()
        link.send(JSONObject().put("t", "pick").put("id", asked.id).put("n", option))
        buzz(1)
    }

    private fun command(kind: String) =
        JSONObject().put("t", kind).put("id", UUID.randomUUID().toString()).put("ts", System.currentTimeMillis())

    private fun stopMic() {
        unheard?.cancel()
        mic.stop()
        micOn = false
        level = 0f
        ListeningService.stop(app)
    }

    private fun dropCommand(why: String) {
        if (!micOn) return
        stopMic()
        link.send(JSONObject().put("t", "stop"))
        show(Mood.Failed, why)
    }

    private fun lostLaptop() {
        val busy = mood in setOf(Mood.Listening, Mood.Thinking, Mood.Working, Mood.Asking)
        stopMic()
        learned = null
        if (busy) show(Mood.Failed, "I lost the laptop. Check there before you try again.")
    }

    private fun whyNotReady() = when (linkState) {
        LinkState.LaptopAsleep -> "Your laptop is offline. Start Munchi on it."
        else -> "Still looking for your laptop."
    }

    // Learning the owner's voice

    fun startLearning() { learned = 0 }

    fun stopLearning() {
        if (micOn) stopMic()
        learned = null
        link.send(JSONObject().put("t", "stop"))
        link.send(JSONObject().put("t", "learn_cancel"))
        rest()
    }

    fun tapLearning() = if (micOn) {
        stopMic()
        link.send(JSONObject().put("t", "done"))
        buzz(1)
    } else listen(learning = true)

    fun forgetVoice() { link.send(JSONObject().put("t", "forget_voice")) }

    // Settings

    fun chooseSpeaks(on: Boolean) { speaks = on; app.saved.speaks = on }
    fun chooseBuzzes(on: Boolean) { buzzes = on; app.saved.buzzes = on }

    // From the laptop

    private fun take(m: JSONObject) {
        when (m.getString("t")) {
            "welcome" -> {
                laptop = Laptop(m.optString("laptop"), m.optBoolean("voice"), m.optBoolean("brain"), m.optBoolean("whatsapp"), m.optBoolean("email"))
                fill(m.optJSONArray("history"))
                if (!m.optBoolean("busy") && mood in setOf(Mood.Thinking, Mood.Working)) rest()
            }
            "history" -> fill(m.optJSONArray("items"))
            "state" -> state(m.getString("s"), m.optString("heard"))
            "partial", "heard" -> { words = m.getString("text"); note = "" }
            "note" -> note = m.getString("text")
            "step" -> {
                val step = Step(m.getInt("n"), m.getString("text"), m.getString("state"))
                val at = steps.indexOfFirst { it.number == step.number }
                if (at >= 0) steps[at] = step else steps.add(step)
                if (step.state == "run") note = ""
            }
            "ask" -> {
                question = Question(m.getInt("id"), m.getString("q"), m.getJSONArray("options").texts())
                mood = Mood.Asking
                buzz(2)
                say(m.getString("q"))
            }
            "ask_done" -> { question = null; if (micOn) stopMic(); if (mood == Mood.Asking) mood = Mood.Working }
            "card" -> card = Card(m.getString("app"), m.getString("to"), m.getString("message"), m.optString("subject"), m.getString("state"))
            "table" -> {
                val rows = m.getJSONArray("rows")
                table = Table(m.getString("title"), List(rows.length()) { rows.getJSONArray(it).let { r -> r.getString(0) to r.getString(1) } })
            }
            "result" -> {
                if (micOn) stopMic()
                val ok = m.getBoolean("ok")
                question = null
                show(if (ok) Mood.Done else Mood.Failed, m.getString("text"))
                buzz(if (ok) 1 else 3)
                say(m.getString("text"))
                link.send(JSONObject().put("t", "history"))
            }
            "alarm" -> { clear(); show(Mood.Alarm, m.getString("text"), 15_000); buzz(6); say(m.getString("text")) }
            "learn" -> {
                if (micOn) stopMic()
                learned = if (m.optBoolean("done")) null else m.getInt("have")
                if (m.optBoolean("done")) show(Mood.Done, "I know your voice now")
                else {
                    mood = Mood.Idle
                    note = if (m.optBoolean("again")) "That was too short. Read the whole sentence." else ""
                }
            }
        }
    }

    private fun state(name: String, heard: String) {
        if (name != "listening" && micOn) stopMic() // the laptop noticed that you finished
        if (heard.isNotEmpty()) words = heard
        if (name == "listening") unheard?.cancel()
        when (name) {
            "listening" -> if (mood != Mood.Asking) mood = Mood.Listening
            "thinking" -> if (mood != Mood.Asking) { resting?.cancel(); mood = Mood.Thinking }
            "working" -> { resting?.cancel(); mood = Mood.Working }
            "idle" -> if (mood == Mood.Listening || mood == Mood.Thinking) rest()
        }
    }

    private fun show(new: Mood, text: String, stay: Long = 9_000) {
        mood = new
        words = text
        note = ""
        resting?.cancel()
        resting = viewModelScope.launch { delay(stay); rest() }
    }

    fun rest() {
        resting?.cancel()
        clear()
        mood = Mood.Idle
    }

    private fun clear() {
        resting?.cancel()
        words = ""; note = ""; question = null; card = null; table = null
        steps.clear()
    }

    private fun fill(items: JSONArray?) {
        items ?: return
        history.clear()
        for (i in 0 until items.length()) items.getJSONObject(i).let {
            history.add(Past(it.getLong("at"), it.getString("heard"), it.getBoolean("ok"), it.getString("result")))
        }
    }

    private fun say(text: String) {
        if (speaks && voiceReady) voice?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "munchi")
    }

    @Suppress("DEPRECATION")
    private fun buzz(times: Int) {
        if (!buzzes) return
        val pattern = LongArray(times * 2) { if (it % 2 == 0) (if (it == 0) 0L else 90L) else 45L }
        app.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createWaveform(pattern, -1))
    }

    override fun onCleared() {
        stopMic()
        link.stop()
        voice?.shutdown()
    }
}

private fun JSONArray.texts() = List(length()) { getString(it) }
