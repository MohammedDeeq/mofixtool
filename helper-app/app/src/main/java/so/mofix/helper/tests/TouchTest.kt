package so.mofix.helper.tests

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import org.json.JSONArray
import org.json.JSONObject

/**
 * Full-screen grid. Every cell the finger passes over turns green. Ends when
 * every cell is hit, on timeout, or when the technician presses volume-down
 * (a dead cell can never be hit, so that is how to end early).
 * data: {cols, rows, hit: [index = row*cols + col], max_pointers,
 *        ended: "all" | "volume" | "timeout"}
 */
class TouchTest(
    private val act: Activity,
    private val cols: Int,
    private val rows: Int,
    private val timeoutSec: Int,
) : HelperTest {
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var grid: TouchGridView
    private lateinit var done: Done

    override fun start(done: Done) {
        this.done = done
        @Suppress("DEPRECATION")
        act.window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)
        grid = TouchGridView(act, cols, rows) { all -> if (all) finish("all") }
        act.setContentView(grid)
        immersive(grid)
        handler.postDelayed({ finish("timeout") }, timeoutSec * 1000L)
    }

    @Suppress("DEPRECATION")
    private fun immersive(v: View) {
        v.systemUiVisibility = (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            or View.SYSTEM_UI_FLAG_FULLSCREEN
            or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
            or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION)
    }

    private var finished = false

    private fun finish(ended: String) {
        if (finished) return
        finished = true
        handler.removeCallbacksAndMessages(null)
        val hit = JSONArray()
        grid.hit.forEachIndexed { i, h -> if (h) hit.put(i) }
        done("pass", JSONObject()
            .put("cols", cols).put("rows", rows)
            .put("hit", hit).put("max_pointers", grid.maxPointers)
            .put("ended", ended), emptyList())
    }

    override fun onKey(keyCode: Int): Boolean {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN) {
            finish("volume")
            return true
        }
        return false
    }

    override fun stop() {
        handler.removeCallbacksAndMessages(null)
    }
}

@SuppressLint("ViewConstructor")
class TouchGridView(
    ctx: Context,
    private val cols: Int,
    private val rows: Int,
    private val onChange: (allHit: Boolean) -> Unit,
) : View(ctx) {
    val hit = BooleanArray(cols * rows)
    var maxPointers = 0
        private set

    private val fill = Paint().apply { style = Paint.Style.FILL }
    private val line = Paint().apply {
        style = Paint.Style.STROKE
        color = 0xFF2A3138.toInt()
        strokeWidth = 2f
    }
    private val label = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Ui.MUTED
        textAlign = Paint.Align.CENTER
        textSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 15f,
            ctx.resources.displayMetrics)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        maxPointers = maxOf(maxPointers, e.pointerCount)
        var changed = false
        for (p in 0 until e.pointerCount) {
            for (h in 0 until e.historySize) {
                changed = mark(e.getHistoricalX(p, h), e.getHistoricalY(p, h)) || changed
            }
            changed = mark(e.getX(p), e.getY(p)) || changed
        }
        if (changed) {
            invalidate()
            onChange(hit.all { it })
        }
        return true
    }

    private fun mark(x: Float, y: Float): Boolean {
        if (width == 0 || height == 0) return false
        val c = (x / width * cols).toInt().coerceIn(0, cols - 1)
        val r = (y / height * rows).toInt().coerceIn(0, rows - 1)
        val i = r * cols + c
        if (hit[i]) return false
        hit[i] = true
        return true
    }

    override fun onDraw(canvas: Canvas) {
        canvas.drawColor(Ui.BG)
        val cw = width.toFloat() / cols
        val ch = height.toFloat() / rows
        for (r in 0 until rows) for (c in 0 until cols) {
            fill.color = if (hit[r * cols + c]) 0xFF14532D.toInt() else Ui.PANEL
            val l = c * cw
            val t = r * ch
            canvas.drawRect(l, t, l + cw, t + ch, fill)
            canvas.drawRect(l, t, l + cw, t + ch, line)
        }
        val left = hit.count { !it }
        if (left > 0) {
            canvas.drawText("Taabo dhammaan godadka · $left ayaa haray",
                width / 2f, height / 2f, label)
            canvas.drawText("Volume ↓ = dhammee · Back = jooji",
                width / 2f, height / 2f + label.textSize * 1.6f, label)
        }
    }
}
