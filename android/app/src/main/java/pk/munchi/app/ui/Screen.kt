package pk.munchi.app.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.SizeTransform
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.min
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import kotlinx.coroutines.delay
import pk.munchi.app.Mood
import pk.munchi.app.MunchiModel
import pk.munchi.app.Task
import pk.munchi.app.link.LinkState

private enum class Page { None, Today, Settings }

@Composable
fun MunchiScreen(model: MunchiModel) {
    val target = dyeFor(if (model.paired) model.mood else Mood.Idle)
    val change = tween<Color>(380)
    val cloth by animateColorAsState(target.cloth, change, label = "cloth")
    val words by animateColorAsState(target.words, change, label = "words")
    val thread by animateColorAsState(target.thread, change, label = "thread")
    val button by animateColorAsState(target.button, change, label = "button")
    val mark by animateColorAsState(target.mark, change, label = "mark")
    val dye = Dye(cloth, words, thread, button, mark)
    var page by remember { mutableStateOf(Page.None) }

    val view = LocalView.current
    val darkIcons = page != Page.None || target.cloth in setOf(Marigold, Cotton, Pista)
    SideEffect {
        (view.context as? android.app.Activity)?.window?.let {
            WindowCompat.getInsetsController(it, view).apply { isAppearanceLightStatusBars = darkIcons; isAppearanceLightNavigationBars = darkIcons }
        }
    }

    Box(Modifier.fillMaxSize().background(dye.cloth).weave(dye.words)) {
        when {
            !model.paired -> PairPage(model, dye)
            model.learned != null -> LearnPage(model, dye)
            else -> Home(model, dye) { page = it }
        }
        AnimatedVisibility(page != Page.None, enter = slideInVertically(tween(320)) { it } + fadeIn(), exit = slideOutVertically(tween(260)) { it } + fadeOut()) {
            val shown = remember { page }
            BackHandler { page = Page.None }
            if (shown == Page.Today) TodayPage(model) { page = Page.None } else SettingsPage(model) { page = Page.None }
        }
    }
}

@Composable
private fun rememberMicGate(onReady: () -> Unit): () -> Unit {
    val context = LocalContext.current
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (it[Manifest.permission.RECORD_AUDIO] == true) onReady()
    }
    return {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) onReady()
        else ask.launch(
            if (Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS)
            else arrayOf(Manifest.permission.RECORD_AUDIO)
        )
    }
}

@Composable
private fun Home(model: MunchiModel, dye: Dye, open: (Page) -> Unit) {
    val tap = rememberMicGate { model.tap() }
    BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding().stitched(dye.thread, 12.dp, 30.dp)) {
        val band = min(maxWidth * 0.8f, maxHeight * 0.4f)
        Column(Modifier.fillMaxSize().padding(horizontal = 30.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Spacer(Modifier.height(30.dp))
            Text("Munchi", style = Type.name, color = dye.words)
            Connection(model, dye)
            Spacer(Modifier.weight(0.7f))
            Band(model.mood, model.micOn, model.level, dye, band, buttonLabel(model), tap)
            Spacer(Modifier.height(14.dp))
            Box(Modifier.fillMaxWidth().weight(2.2f), contentAlignment = Alignment.TopCenter) { Below(model, dye) }
            model.others.forEach { Strip(it) }
            Row(Modifier.fillMaxWidth().padding(bottom = 26.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                when {
                    model.micOn -> Quiet("Cancel", dye) { model.cancel() }
                    model.working -> Quiet("Stop", dye) { model.stopWork() }
                    else -> Quiet("Today", dye) { open(Page.Today) }
                }
                Quiet("Settings", dye) { open(Page.Settings) }
            }
        }
    }
}

private fun buttonLabel(model: MunchiModel) = when {
    model.micOn -> "I'm done speaking"
    else -> "Speak"
}

@Composable
private fun Connection(model: MunchiModel, dye: Dye) {
    val (text, good) = when (model.linkState) {
        LinkState.Ready -> (if (model.via == "USB") "Laptop connected by cable" else "Laptop connected") to true
        LinkState.LaptopAsleep -> "Laptop is offline" to false
        else -> "Looking for your laptop" to false
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier.size(11.dp).clip(CircleShape).background(if (good) dye.thread else Color.Transparent)
                .stitched(dye.thread, 1.dp, 6.dp)
        )
        Spacer(Modifier.width(9.dp))
        Text(text, style = Type.firm, color = dye.words)
    }
}

@Composable
private fun Quiet(text: String, dye: Dye, onTap: () -> Unit) {
    Box(
        Modifier.clip(RoundedCornerShape(24.dp)).clickable(role = Role.Button, onClick = onTap).heightIn(min = 48.dp).padding(horizontal = 14.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text, style = Type.firm, color = dye.words) }
}

private val IDEAS = listOf(
    "Change my desktop theme", "Play lofi music on YouTube", "Set a timer for 10 minutes", "Open the calculator",
    "Take a screenshot", "Turn the volume up", "Who owes me money?", "Search Google for Karachi weather",
)

@Composable
private fun Below(model: MunchiModel, dye: Dye) {
    AnimatedContent(model.mood, transitionSpec = { fadeIn(tween(220, 90)) togetherWith fadeOut(tween(120)) using SizeTransform(clip = false) }, label = "below") { mood ->
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when (mood) {
                Mood.Idle -> Idle(model, dye)
                Mood.Asking -> Asking(model, dye)
                else -> {
                    val waiting = when (mood) {
                        Mood.Listening -> "I'm listening"
                        Mood.Thinking -> "Let me see"
                        else -> "On it"
                    }
                    Text(model.words.ifEmpty { waiting }, style = Type.loud, color = dye.words, textAlign = TextAlign.Center)
                    if (mood == Mood.Listening) Text("Tap again when you're done", style = Type.body, color = dye.words)
                    if (model.note.isNotEmpty()) Text(model.note, style = Type.body, color = dye.words, textAlign = TextAlign.Center)
                    if (model.card != null) CardSlip(model) else if (model.table != null) TableSlip(model)
                    if (model.steps.isNotEmpty() && model.card == null && model.table == null) Knots(model, dye)
                }
            }
        }
    }
}

@Composable
private fun Idle(model: MunchiModel, dye: Dye) {
    var idea by remember { mutableIntStateOf(0) }
    LaunchedEffect(Unit) { while (true) { delay(4200); idea = (idea + 1) % IDEAS.size } }
    Text("Tap and speak", style = Type.loud, color = dye.words)
    AnimatedContent(idea, transitionSpec = { fadeIn(tween(400)) togetherWith fadeOut(tween(250)) }, label = "idea") {
        Text("“${IDEAS[it]}”", style = Type.body, color = dye.words, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
    }
    val laptop = model.laptop
    if (model.linkState == LinkState.Ready && laptop != null && !laptop.knowsVoice) {
        Box(
            Modifier.clip(RoundedCornerShape(26.dp)).background(dye.thread).clickable(role = Role.Button) { model.startLearning() }
                .heightIn(min = 52.dp).padding(horizontal = 22.dp),
            contentAlignment = Alignment.Center,
        ) { Text("Teach Munchi your voice", style = Type.firm, color = Ink) }
    }
}

@Composable
private fun Asking(model: MunchiModel, dye: Dye) {
    val question = model.question ?: return
    Text(question.text, style = Type.loud, color = dye.words, textAlign = TextAlign.Center)
    question.options.forEachIndexed { i, option ->
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(28.dp)).background(Madder).clickable(role = Role.Button) { model.pick(i) }
                .heightIn(min = 56.dp).padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(34.dp).clip(CircleShape).background(Marigold), contentAlignment = Alignment.Center) {
                Text("${i + 1}", style = Type.firm, color = Ink)
            }
            Spacer(Modifier.width(14.dp))
            Text(option, style = Type.firm, color = Cotton, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
    Text(model.note.ifEmpty { "Tap one, or tap the mic and say it" }, style = Type.body, color = dye.words, textAlign = TextAlign.Center)
}

/** A job that goes on while another one is shown large. */
@Composable
private fun Strip(job: Task) {
    val dye = dyeFor(job.mood)
    Row(
        Modifier.padding(top = 6.dp).clip(RoundedCornerShape(20.dp)).background(if (job.ended) dye.cloth else Indigo).heightIn(min = 40.dp).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(12.dp).clip(CircleShape).background(if (job.ended) dye.words else Marigold))
        Spacer(Modifier.width(10.dp))
        Text(job.note.ifEmpty { job.words }, style = Type.small, color = if (job.ended) dye.words else Cotton, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun Knots(model: MunchiModel, dye: Dye) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        model.steps.takeLast(4).forEach { step ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier.size(14.dp).clip(CircleShape)
                        .background(if (step.state == "ok") dye.thread else Color.Transparent).stitched(dye.thread, 1.dp, 7.dp, 2.5.dp)
                )
                Spacer(Modifier.width(12.dp))
                Text(step.text, style = Type.body, color = dye.words)
            }
        }
    }
}

@Composable
private fun CardSlip(model: MunchiModel) {
    val card = model.card ?: return
    Chit(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("${if (card.app == "email") "Email" else "WhatsApp"} to ${card.to}", style = Type.firm, color = Madder)
            if (card.subject.isNotEmpty()) Text(card.subject, style = Type.firm, color = Ink)
            Text(card.message, style = Type.body, color = Ink, maxLines = 6, overflow = TextOverflow.Ellipsis)
            if (card.state != "sending") {
                val sent = card.state == "sent"
                Stamp(if (sent) "SENT" else "NOT SENT", if (sent) Leaf else Madder, Modifier.align(Alignment.End).padding(top = 6.dp, end = 4.dp))
            }
        }
    }
}

@Composable
private fun TableSlip(model: MunchiModel) {
    val table = model.table ?: return
    Chit(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
        Column {
            Text(table.title, style = Type.stamp, color = Madder)
            table.rows.forEach { (first, second) ->
                Box(Modifier.fillMaxWidth().height(1.dp).background(Indigo.copy(alpha = 0.2f)))
                Row(Modifier.padding(vertical = 7.dp)) {
                    Text(first, style = Type.firm, color = Indigo, modifier = Modifier.width(92.dp))
                    Text(second, style = Type.body, color = Ink)
                }
            }
        }
    }
}

// Pairing

@Composable
private fun PairPage(model: MunchiModel, dye: Dye) {
    var problem by remember { mutableStateOf("") }
    val scan = rememberLauncherForActivityResult(ScanContract()) { result ->
        if (result.contents != null && !model.pair(result.contents)) problem = "That isn't a Munchi code. Run “munchi pair” on the laptop."
    }
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().stitched(dye.thread, 12.dp, 30.dp).padding(horizontal = 36.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Spacer(Modifier.weight(0.5f))
        val startScan = {
            scan.launch(ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setPrompt("Point at the code on your laptop").setBeepEnabled(false).setOrientationLocked(true))
        }
        Band(Mood.Idle, false, 0f, dye, 230.dp, "Scan the code", startScan)
        Spacer(Modifier.height(18.dp))
        Text("Munchi", style = Type.name, color = dye.words)
        Text("Speak here. Your laptop does it.", style = Type.loud, color = dye.words, textAlign = TextAlign.Center)
        Spacer(Modifier.height(16.dp))
        Text("On your laptop, run “munchi pair”, then scan the code it shows.", style = Type.body, color = dye.words, textAlign = TextAlign.Center)
        Spacer(Modifier.weight(1f))
        if (problem.isNotEmpty()) Text(problem, style = Type.body, color = Marigold, textAlign = TextAlign.Center)
        Spacer(Modifier.height(14.dp))
        BigButton("Scan the code", Marigold, Ink, startScan)
        Spacer(Modifier.height(44.dp))
    }
}

@Composable
fun BigButton(text: String, cloth: Color, words: Color, onTap: () -> Unit) {
    Box(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(30.dp)).background(cloth).clickable(role = Role.Button, onClick = onTap).heightIn(min = 60.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text, style = Type.firm, color = words) }
}

// Learning the owner's voice

private val SENTENCES = listOf(
    "Munchi, open YouTube and play my favourite song.",
    "Send a message to my friend saying I will be there in ten minutes.",
    "Set the volume to fifty percent and turn on dark mode.",
    "Remind me to call the supplier tomorrow morning at nine.",
    "Take a screenshot, then open the calculator on my laptop.",
)

@Composable
private fun LearnPage(model: MunchiModel, dye: Dye) {
    BackHandler { model.stopLearning() }
    val done = model.learned ?: return
    val tap = rememberMicGate { model.tapLearning() }
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().stitched(dye.thread, 12.dp, 30.dp).padding(horizontal = 34.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Spacer(Modifier.height(34.dp))
        Text("Your voice", style = Type.page, color = dye.words)
        Text("Read each sentence in your normal voice. Munchi will only listen to you.", style = Type.body, color = dye.words, textAlign = TextAlign.Center)
        Spacer(Modifier.weight(1f))
        Text("“${SENTENCES[done.coerceAtMost(SENTENCES.lastIndex)]}”", style = Type.loud, color = dye.words, textAlign = TextAlign.Center)
        Spacer(Modifier.height(10.dp))
        Text("${done + 1} of ${SENTENCES.size}", style = Type.firm, color = dye.words)
        Spacer(Modifier.height(8.dp))
        Text(model.note, style = Type.body, color = dye.words, textAlign = TextAlign.Center, minLines = 2)
        Spacer(Modifier.weight(1f))
        Band(model.mood, model.micOn, model.level, dye, 240.dp, if (model.micOn) "I'm done reading" else "Start reading", tap)
        Text(if (model.micOn) "Tap when you've read it" else "Tap, then read it aloud", style = Type.body, color = dye.words)
        Spacer(Modifier.height(10.dp))
        Quiet("Not now", dye) { model.stopLearning() }
        Spacer(Modifier.height(28.dp))
    }
}
