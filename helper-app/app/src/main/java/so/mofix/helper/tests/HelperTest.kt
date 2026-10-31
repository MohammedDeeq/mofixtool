package so.mofix.helper.tests

import android.app.Activity
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject

/** status, data, errors — see the protocol table in docs/helper-app.md. */
typealias Done = (status: String, data: JSONObject, errors: List<String>) -> Unit

interface HelperTest {
    /** Build the UI and start; call [done] exactly once (main thread). */
    fun start(done: Done)

    /** Release sensors / camera / audio. Safe to call more than once. */
    fun stop() {}

    /** Hardware keys (e.g. volume-down = finish early). Return true if handled. */
    fun onKey(keyCode: Int): Boolean = false
}

/** Minimal dark UI matching the Mofixtool desktop palette. */
object Ui {
    const val BG = 0xFF0E1114.toInt()
    const val PANEL = 0xFF171B20.toInt()
    const val TEXT = 0xFFE6E8EB.toInt()
    const val MUTED = 0xFF9AA3AD.toInt()
    const val ACCENT = 0xFF38BDF8.toInt()
    const val OK = 0xFF4ADE80.toInt()
    const val WARN = 0xFFF5B544.toInt()

    class Screen(val root: View, val title: TextView, val body: TextView, val status: TextView)

    fun screen(act: Activity, title: String, body: String): Screen {
        val pad = (24 * act.resources.displayMetrics.density).toInt()
        val root = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(BG)
            setPadding(pad, pad * 2, pad, pad)
            fitsSystemWindows = true
        }
        val t = text(act, title, 26f, TEXT, bold = true)
        val b = text(act, body, 20f, TEXT).apply { setPadding(0, pad, 0, pad) }
        val s = text(act, "", 16f, MUTED)
        root.addView(t)
        root.addView(b)
        root.addView(s)
        return Screen(root, t, b, s)
    }

    fun message(act: Activity, title: String, body: String): View =
        screen(act, title, body).root

    fun text(act: Activity, value: String, sp: Float, color: Int, bold: Boolean = false) =
        TextView(act).apply {
            text = value
            textSize = sp
            setTextColor(color)
            gravity = Gravity.CENTER
            if (bold) typeface = Typeface.DEFAULT_BOLD
        }
}
