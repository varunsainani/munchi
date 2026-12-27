package pk.munchi.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.spring
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** A fine weave, so the colour reads as cloth and not as flat paint. */
fun Modifier.weave(colour: Color): Modifier = drawWithCache {
    val gap = 5.dp.toPx()
    val lines = Path()
    var x = 0f
    while (x < size.width) { lines.moveTo(x, 0f); lines.lineTo(x, size.height); x += gap }
    var y = 0f
    while (y < size.height) { lines.moveTo(0f, y); lines.lineTo(size.width, y); y += gap }
    onDrawBehind { drawPath(lines, colour, alpha = 0.05f, style = Stroke(1.2f)) }
}

fun Modifier.stitched(colour: Color, inset: Dp, corner: Dp, thick: Dp = 2.dp): Modifier = drawBehind {
    val edge = inset.toPx()
    drawRoundRect(
        colour, Offset(edge, edge), Size(size.width - edge * 2, size.height - edge * 2), CornerRadius(corner.toPx()), alpha = 0.8f,
        style = Stroke(thick.toPx(), cap = StrokeCap.Round, pathEffect = PathEffect.dashPathEffect(floatArrayOf(10.dp.toPx(), 8.dp.toPx()))),
    )
}

/** A slip of paper, set down slightly crooked. */
@Composable
fun Chit(modifier: Modifier = Modifier, tilt: Float = -0.6f, content: @Composable BoxScope.() -> Unit) {
    Box(
        modifier
            .graphicsLayer { rotationZ = tilt; shadowElevation = 6.dp.toPx(); shape = RoundedCornerShape(12.dp); clip = true }
            .background(Cotton)
            .padding(horizontal = 20.dp, vertical = 16.dp),
        content = content,
    )
}

@Composable
fun Stamp(text: String, colour: Color, modifier: Modifier = Modifier) {
    val drop = remember { Animatable(1.8f) }
    LaunchedEffect(text) { drop.animateTo(1f, spring(dampingRatio = 0.6f, stiffness = 700f)) }
    Box(
        modifier
            .graphicsLayer { scaleX = drop.value; scaleY = drop.value; rotationZ = -8f; alpha = (2 - drop.value).coerceIn(0f, 1f) }
            .drawBehind { drawRoundRect(colour, cornerRadius = CornerRadius(8.dp.toPx()), style = Stroke(3.dp.toPx())) }
            .padding(horizontal = 14.dp, vertical = 1.dp),
    ) { Text(text, style = Type.stamp, color = colour) }
}
