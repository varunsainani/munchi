package pk.munchi.app.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import pk.munchi.app.Mood

private const val TAU = (2 * PI).toFloat()

/** The wrist band as a button. Its threads loosen with your voice and tighten when it is done. */
@Composable
fun Band(mood: Mood, micOn: Boolean, level: Float, dye: Dye, size: Dp, label: String, onTap: () -> Unit) {
    val touch = remember { MutableInteractionSource() }
    val pressed by touch.collectIsPressedAsState()
    val press by animateFloatAsState(if (pressed) 0.94f else 1f, spring(dampingRatio = 0.5f), label = "press")
    val energy by animateFloatAsState(
        when {
            micOn -> 0.25f + level * 0.95f
            mood == Mood.Thinking -> 0.4f
            mood == Mood.Working -> 0.22f
            mood == Mood.Alarm -> 0.9f
            else -> 0.1f
        }, tween(110, easing = LinearEasing), label = "energy",
    )
    val closed by animateFloatAsState(if (mood == Mood.Done) 0.85f else 0f, spring(dampingRatio = 0.55f), label = "closed")
    var time by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        val begin = withFrameNanos { it }
        while (true) withFrameNanos { time = (it - begin) / 1e9f }
    }

    Box(Modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) { threads(dye.thread, time, energy, closed, turning = !micOn && (mood == Mood.Thinking || mood == Mood.Working)) }
        Canvas(
            Modifier
                .size(size * 0.6f)
                .scale(press)
                .clip(CircleShape)
                .clickable(touch, indication = null, role = Role.Button, onClick = onTap)
                .semantics { contentDescription = label },
        ) {
            drawCircle(dye.button)
            val mark = this.size.minDimension * 0.42f
            when {
                micOn || mood == Mood.Thinking || mood == Mood.Working -> stopMark(dye.mark, mark * 0.72f)
                mood == Mood.Done -> tick(dye.mark, mark)
                else -> micMark(dye.mark, mark)
            }
        }
    }
}

private fun DrawScope.threads(colour: Color, t: Float, energy: Float, closed: Float, turning: Boolean) {
    val radius = size.minDimension * 0.385f
    rotate(if (turning) t * 80f % 360 else 0f) {
        for (thread in 0 until 5) {
            val swing = (0.04f + energy * 0.16f) * radius * (1 - closed)
            val phase = thread * TAU / 5 + t * (0.9f + energy * 1.4f) * (if (thread % 2 == 0) 1 else -1)
            val path = Path()
            for (i in 0..180) {
                val angle = i / 180f * TAU
                val r = radius + swing * sin(8 * angle + phase) + swing * 0.45f * sin(3 * angle - phase * 0.7f)
                val x = center.x + r * cos(angle)
                val y = center.y + r * sin(angle)
                if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            path.close()
            drawPath(path, colour, alpha = if (thread == 0) 0.95f else 0.6f, style = Stroke((if (thread == 0) 3.2f else 2.2f).dp.toPx(), join = StrokeJoin.Round))
        }
    }
}

private fun DrawScope.micMark(colour: Color, tall: Float) {
    val wide = tall * 0.44f
    val top = center.y - tall * 0.62f
    val head = tall * 0.78f
    drawRoundRect(colour, Offset(center.x - wide / 2, top), Size(wide, head), CornerRadius(wide / 2))
    val stroke = Stroke(tall * 0.085f, cap = StrokeCap.Round)
    val cup = tall * 0.84f
    drawArc(colour, 0f, 180f, false, Offset(center.x - cup / 2, top + head * 0.5f - cup * 0.18f), Size(cup, cup * 0.86f), style = stroke)
    val base = top + head * 0.5f - cup * 0.18f + cup * 0.86f
    drawLine(colour, Offset(center.x, base), Offset(center.x, base + tall * 0.2f), stroke.width, StrokeCap.Round)
    drawLine(colour, Offset(center.x - tall * 0.24f, base + tall * 0.2f), Offset(center.x + tall * 0.24f, base + tall * 0.2f), stroke.width, StrokeCap.Round)
}

private fun DrawScope.stopMark(colour: Color, side: Float) =
    drawRoundRect(colour, Offset(center.x - side / 2, center.y - side / 2), Size(side, side), CornerRadius(side * 0.2f))

private fun DrawScope.tick(colour: Color, side: Float) {
    val path = Path().apply {
        moveTo(center.x - side * 0.5f, center.y + side * 0.02f)
        lineTo(center.x - side * 0.14f, center.y + side * 0.36f)
        lineTo(center.x + side * 0.52f, center.y - side * 0.36f)
    }
    drawPath(path, colour, style = Stroke(side * 0.17f, cap = StrokeCap.Round, join = StrokeJoin.Round))
}
