package so.mofix.helper

import android.content.Context
import android.util.Base64
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Writes a protocol-1 result where the PC (mofixtool/diagnostics/helper.py)
 * looks for it:
 *  1. getExternalFilesDir(null)/results/<session>.json  (adb shell cat)
 *  2. logcat tag MofixHelper: "MOFIX_RESULT <session> <n>/<total> <base64>"
 */
object ResultWriter {
    const val TAG = "MofixHelper"
    private const val PROTOCOL = 1
    private const val CHUNK = 3000          // logcat lines are capped near 4 KB

    fun write(
        ctx: Context, session: String, test: String, status: String,
        started: Double, data: JSONObject, errors: List<String>,
    ) {
        val json = JSONObject()
            .put("protocol", PROTOCOL)
            .put("session", session)
            .put("test", test)
            .put("status", status)
            .put("started", started)
            .put("finished", System.currentTimeMillis() / 1000.0)
            .put("data", data)
            .put("errors", JSONArray(errors))
            .toString()

        try {
            val dir = File(ctx.getExternalFilesDir(null), "results").apply { mkdirs() }
            // write + rename so the PC never reads a half-written file
            val tmp = File(dir, "$session.json.tmp")
            tmp.writeText(json)
            if (!tmp.renameTo(File(dir, "$session.json"))) {
                Log.w(TAG, "rename failed; logcat only")
            }
        } catch (e: Exception) {
            Log.w(TAG, "result file failed: $e")
        }

        val b64 = Base64.encodeToString(json.toByteArray(Charsets.UTF_8), Base64.NO_WRAP)
        val parts = b64.chunked(CHUNK)
        parts.forEachIndexed { i, part ->
            Log.i(TAG, "MOFIX_RESULT $session ${i + 1}/${parts.size} $part")
        }
    }
}
