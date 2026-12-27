package pk.munchi.app.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import pk.munchi.app.Mood
import pk.munchi.app.R

// The same dyes as the laptop bar, so the phone and the projector change together.
val Madder = Color(0xFF8C1C3B)
val Marigold = Color(0xFFF6A82B)
val Indigo = Color(0xFF163161)
val Cotton = Color(0xFFFFF4E3)
val Pista = Color(0xFFCCE3A7)
val Ink = Color(0xFF2B0B18)
val Leaf = Color(0xFF214F2E)

data class Dye(val cloth: Color, val words: Color, val thread: Color, val button: Color, val mark: Color)

fun dyeFor(mood: Mood) = when (mood) {
    Mood.Idle -> Dye(Madder, Cotton, Marigold, Marigold, Ink)
    Mood.Listening -> Dye(Marigold, Ink, Madder, Madder, Cotton)
    Mood.Thinking, Mood.Working -> Dye(Indigo, Cotton, Marigold, Cotton, Indigo)
    Mood.Asking -> Dye(Cotton, Madder, Madder, Marigold, Ink)
    Mood.Done -> Dye(Pista, Leaf, Leaf, Leaf, Pista)
    Mood.Failed -> Dye(Madder, Cotton, Marigold, Marigold, Ink)
    Mood.Alarm -> Dye(Marigold, Ink, Madder, Madder, Cotton)
}

@OptIn(ExperimentalTextApi::class)
private fun anek(weight: Int, width: Float) =
    Font(R.font.anek_latin, FontWeight(weight), variationSettings = FontVariation.Settings(FontVariation.weight(weight), FontVariation.width(width)))

val Anek = FontFamily(anek(450, 100f), anek(560, 98f), anek(660, 92f))
val Rozha = FontFamily(Font(R.font.rozha_one))

object Type {
    val name = TextStyle(fontFamily = Rozha, fontSize = 46.sp, lineHeight = 50.sp)
    val stamp = TextStyle(fontFamily = Rozha, fontSize = 26.sp, letterSpacing = 1.sp)
    val page = TextStyle(fontFamily = Rozha, fontSize = 34.sp, lineHeight = 38.sp)
    val loud = TextStyle(fontFamily = Anek, fontWeight = FontWeight(660), fontSize = 27.sp, lineHeight = 33.sp)
    val body = TextStyle(fontFamily = Anek, fontWeight = FontWeight(450), fontSize = 18.sp, lineHeight = 25.sp)
    val firm = TextStyle(fontFamily = Anek, fontWeight = FontWeight(560), fontSize = 18.sp, lineHeight = 24.sp)
    val small = TextStyle(fontFamily = Anek, fontWeight = FontWeight(450), fontSize = 15.sp, lineHeight = 20.sp)
}
