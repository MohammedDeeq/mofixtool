package so.mofix.helper

import android.app.Activity
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.KeyEvent
import android.view.WindowManager
import org.json.JSONObject
import so.mofix.helper.tests.AudioLoopTest
import so.mofix.helper.tests.CameraTest
import so.mofix.helper.tests.HelperTest
import so.mofix.helper.tests.SensorTest
import so.mofix.helper.tests.TouchTest
import so.mofix.helper.tests.Ui

/**
 * Entry point, launched by the PC:
 *   am start -n so.mofix.helper/.RunTestActivity
 *       --es mofix.test <touch|sensors|camera|audio_loop> --es mofix.session <id> ...
 * Runs exactly one test, writes its result once, then finishes.
 */
class RunTestActivity : Activity() {
    private var test: HelperTest? = null
    private var reported = false
    private var session = ""
    private var testName = ""
    private var started = 0.0

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }

        testName = intent.getStringExtra("mofix.test").orEmpty()
        session = intent.getStringExtra("mofix.session").orEmpty()
        started = System.currentTimeMillis() / 1000.0
        if (session.isEmpty()) {
            setContentView(Ui.message(this, "Mofix Helper",
                "App-kan waxaa furaya Mofixtool (PC) inta baaritaanku socdo."))
            return
        }

        test = when (testName) {
            "touch" -> TouchTest(this,
                cols = intent.getIntExtra("mofix.cols", 4).coerceIn(1, 12),
                rows = intent.getIntExtra("mofix.rows", 6).coerceIn(1, 20),
                timeoutSec = intent.getIntExtra("mofix.timeout", 60).coerceIn(5, 300))
            "sensors" -> SensorTest(this,
                seconds = intent.getIntExtra("mofix.seconds", 20).coerceIn(6, 120))
            "camera" -> CameraTest(this,
                facing = intent.getStringExtra("mofix.facing") ?: "all")
            "audio_loop" -> AudioLoopTest(this,
                toneHz = intent.getIntExtra("mofix.tone_hz", 1000).coerceIn(200, 8000))
            else -> null
        }
        val t = test
        if (t == null) {
            report("skip", JSONObject(), listOf("unknown test '$testName'"))
            return
        }
        Log.i(ResultWriter.TAG, "start $testName session $session")
        t.start { status, data, errors -> report(status, data, errors) }
    }

    /** Called once per run, on the main thread; later calls are ignored. */
    private fun report(status: String, data: JSONObject, errors: List<String>) {
        if (reported) return
        reported = true
        test?.stop()
        ResultWriter.write(this, session, testName, status, started, data, errors)
        finish()
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean =
        test?.onKey(keyCode) == true || super.onKeyDown(keyCode, event)

    @Deprecated("Back = technician aborts the test")
    override fun onBackPressed() {
        if (session.isNotEmpty() && !reported) {
            report("aborted", JSONObject(), listOf("farsamayaqaanka ayaa joojiyay"))
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    override fun onDestroy() {
        if (session.isNotEmpty() && !reported) {
            // killed (force-stop / swipe away) before finishing
            reported = true
            test?.stop()
            ResultWriter.write(this, session, testName, "aborted", started,
                JSONObject(), listOf("activity destroyed"))
        }
        super.onDestroy()
    }
}
