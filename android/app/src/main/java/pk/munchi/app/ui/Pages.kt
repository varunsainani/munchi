package pk.munchi.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import pk.munchi.app.MunchiModel
import pk.munchi.app.Past

@Composable
private fun Paper(title: String, close: () -> Unit, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize().background(Cotton).weave(Madder).safeDrawingPadding().padding(horizontal = 24.dp)) {
        Row(Modifier.fillMaxWidth().padding(top = 18.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(title, style = Type.page, color = Madder, modifier = Modifier.weight(1f))
            Box(
                Modifier.clip(RoundedCornerShape(24.dp)).clickable(role = Role.Button, onClick = close).heightIn(min = 48.dp).padding(horizontal = 14.dp),
                contentAlignment = Alignment.Center,
            ) { Text("Close", style = Type.firm, color = Madder) }
        }
        content()
    }
}

/** The day's ledger: everything Munchi did, newest first. */
@Composable
fun TodayPage(model: MunchiModel, close: () -> Unit) = Paper("Today", close) {
    val start = remember { Calendar.getInstance().apply { set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0); set(Calendar.SECOND, 0) }.timeInMillis }
    val today = model.history.filter { it.at >= start && it.heard.isNotEmpty() }
    if (today.isEmpty()) {
        Text("Nothing yet today. Tap the band and ask for something.", style = Type.body, color = Ink, modifier = Modifier.padding(top = 20.dp))
    }
    LazyColumn(Modifier.fillMaxSize()) { items(today) { Entry(it) } }
}

private val clock = SimpleDateFormat("h:mm a", Locale.US)

@Composable
private fun Entry(past: Past) {
    Column {
        Row(Modifier.padding(vertical = 13.dp)) {
            Text(clock.format(Date(past.at)), style = Type.firm, color = Indigo, modifier = Modifier.width(88.dp))
            Column(Modifier.weight(1f)) {
                Text(past.result, style = Type.firm, color = if (past.ok) Leaf else Madder)
                Text("“${past.heard}”", style = Type.small, color = Ink)
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(Indigo.copy(alpha = 0.2f)))
    }
}

@Composable
fun SettingsPage(model: MunchiModel, close: () -> Unit) = Paper("Settings", close) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        var typed by remember { mutableStateOf("") }
        val send = { if (typed.isNotBlank()) { model.type(typed); typed = ""; close() } }
        Text("Type a command", style = Type.firm, color = Madder, modifier = Modifier.padding(top = 10.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            BasicTextField(
                typed, { typed = it }, singleLine = true, textStyle = Type.body.copy(color = Ink),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send), keyboardActions = KeyboardActions(onSend = { send() }),
                modifier = Modifier.weight(1f).clip(RoundedCornerShape(14.dp)).background(Marigold.copy(alpha = 0.22f))
                    .onPreviewKeyEvent {
                        // Swallow the whole key press, or its second half would press the mic button behind this page.
                        val enter = it.key == Key.Enter || it.key == Key.NumPadEnter
                        if (enter && it.type == KeyEventType.KeyUp) send()
                        enter
                    }
                    .padding(16.dp),
                decorationBox = { field -> if (typed.isEmpty()) Text("Open the calculator", style = Type.body, color = Ink.copy(alpha = 0.62f)); field() },
            )
            Spacer(Modifier.width(10.dp))
            Box(
                Modifier.clip(RoundedCornerShape(14.dp)).background(Madder).clickable(role = Role.Button, onClick = send).heightIn(min = 56.dp).padding(horizontal = 20.dp),
                contentAlignment = Alignment.Center,
            ) { Text("Do it", style = Type.firm, color = Cotton) }
        }
        Spacer(Modifier.height(14.dp))
        Choice("Say replies out loud", model.speaks, model::chooseSpeaks)
        Choice("Vibrate", model.buzzes, model::chooseBuzzes)
        Spacer(Modifier.height(10.dp))

        val laptop = model.laptop
        if (laptop != null) {
            Text(laptop.name.ifEmpty { "Your laptop" }, style = Type.firm, color = Madder, modifier = Modifier.padding(top = 8.dp))
            Fact("Your voice", if (laptop.knowsVoice) "Learned" else "Not learned yet")
            Fact("Harder commands", if (laptop.hasBrain) "On" else "Needs a Gemini key")
            Fact("WhatsApp", if (laptop.hasWhatsApp) "Ready" else "Not set up")
            Fact("Email", if (laptop.hasEmail) "Ready" else "Not set up")
            Spacer(Modifier.height(16.dp))
            BigButton(if (laptop.knowsVoice) "Teach my voice again" else "Teach Munchi my voice", Marigold, Ink) { close(); model.startLearning() }
            if (laptop.knowsVoice) Plain("Listen to anyone") { model.forgetVoice() }
        }
        var sure by remember { mutableStateOf(false) }
        Plain(if (sure) "Tap again to unpair this laptop" else "Unpair this laptop") { if (sure) { close(); model.unpair() } else sure = true }
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
private fun Fact(name: String, value: String) = Row(Modifier.fillMaxWidth().padding(vertical = 7.dp)) {
    Text(name, style = Type.body, color = Ink, modifier = Modifier.weight(1f))
    Text(value, style = Type.firm, color = Indigo)
}

@Composable
private fun Plain(text: String, onTap: () -> Unit) = Box(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).clickable(role = Role.Button, onClick = onTap).heightIn(min = 52.dp),
    contentAlignment = Alignment.Center,
) { Text(text, style = Type.firm, color = Madder) }

@Composable
private fun Choice(name: String, on: Boolean, choose: (Boolean) -> Unit) = Row(
    Modifier.fillMaxWidth().toggleable(on, role = Role.Switch, onValueChange = choose).heightIn(min = 54.dp), verticalAlignment = Alignment.CenterVertically,
) {
    Text(name, style = Type.body, color = Ink, modifier = Modifier.weight(1f))
    val slide by animateDpAsState(if (on) 24.dp else 0.dp, label = "slide")
    Box(Modifier.size(54.dp, 30.dp).clip(CircleShape).background(if (on) Leaf else Ink.copy(alpha = 0.3f)).padding(3.dp)) {
        Box(Modifier.offset(x = slide).size(24.dp).clip(CircleShape).background(Cotton))
    }
}
