package so.mofix.helper.tests

import android.app.Activity
import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Three guided steps:
 *   1. lay the phone flat     -> accelerometer magnitude (≈ 9.8 m/s²)
 *   2. rotate the phone       -> gyroscope peak rad/s
 *   3. cover the top, uncover -> proximity near + far
 * Raw numbers only; mofixtool/diagnostics/guided.py decides pass/fail.
 */
class SensorTest(private val act: Activity, seconds: Int) : HelperTest, SensorEventListener {
    private val sm = act.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val acc: Sensor? = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    private val gyro: Sensor? = sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE)
    private val prox: Sensor? = sm.getDefaultSensor(Sensor.TYPE_PROXIMITY)

    private val flatMs = 4000L
    private val stepMs = max(4000L, (seconds * 1000L - flatMs) / 2)

    private val handler = Handler(Looper.getMainLooper())
    private lateinit var done: Done
    private lateinit var ui: Ui.Screen
    private var phase = 0

    private var accSamples = 0
    private var flatSum = 0.0
    private var flatN = 0
    private var gyroSamples = 0
    private var gyroMax = 0.0
    private var proxSamples = 0
    private var near = false
    private var far = false

    override fun start(done: Done) {
        this.done = done
        ui = Ui.screen(act, "Sensor-yada", "")
        act.setContentView(ui.root)
        for (s in listOfNotNull(acc, gyro, prox)) {
            sm.registerListener(this, s, SensorManager.SENSOR_DELAY_GAME)
        }
        phaseFlat()
    }

    private fun phaseFlat() {
        phase = 1
        ui.body.text = "1 / 3\nDhig teleefanka miiska, ha taaban."
        handler.postDelayed({ phaseRotate() }, flatMs)
    }

    private fun phaseRotate() {
        phase = 2
        if (gyro == null) return phaseProximity()
        ui.body.text = "2 / 3\nQaado teleefanka oo dhowr jeer wareeji."
        handler.postDelayed({ phaseProximity() }, stepMs)
    }

    private fun phaseProximity() {
        if (phase == 3) return
        handler.removeCallbacksAndMessages(null)
        phase = 3
        if (prox == null) return finish()
        ui.body.text = "3 / 3\nGacanta saar qaybta sare ee shaashadda, kadib ka qaad."
        handler.postDelayed({ finish() }, stepMs)
    }

    override fun onSensorChanged(e: SensorEvent) {
        when (e.sensor.type) {
            Sensor.TYPE_ACCELEROMETER -> {
                accSamples++
                if (phase == 1) {
                    val (x, y, z) = Triple(e.values[0], e.values[1], e.values[2])
                    flatSum += sqrt((x * x + y * y + z * z).toDouble())
                    flatN++
                }
            }
            Sensor.TYPE_GYROSCOPE -> {
                gyroSamples++
                if (phase == 2) {
                    gyroMax = max(gyroMax, e.values.take(3).maxOf { abs(it) }.toDouble())
                    ui.status.text = "wareeg: %.1f rad/s".format(gyroMax)
                    if (gyroMax >= 1.5) phaseProximity()        // clearly works
                }
            }
            Sensor.TYPE_PROXIMITY -> {
                proxSamples++
                val range = e.sensor.maximumRange
                if (e.values[0] < range) near = true else far = true
                if (phase == 3) {
                    ui.status.text = "near: ${if (near) "✓" else "–"}   far: ${if (far) "✓" else "–"}"
                    if (near && far) handler.postDelayed({ finish() }, 300)
                }
            }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun finish() {
        if (phase == 4) return
        phase = 4
        stop()
        val data = JSONObject()
            .put("accelerometer", JSONObject()
                .put("present", acc != null)
                .put("samples", accSamples)
                .put("magnitude_mean", if (flatN > 0) flatSum / flatN else 0.0)
                .put("name", acc?.name ?: ""))
            .put("gyroscope", JSONObject()
                .put("present", gyro != null)
                .put("samples", gyroSamples)
                .put("max_abs", gyroMax)
                .put("name", gyro?.name ?: ""))
            .put("proximity", JSONObject()
                .put("present", prox != null)
                .put("samples", proxSamples)
                .put("near", near)
                .put("far", far)
                .put("max_range", prox?.maximumRange?.toDouble() ?: 0.0)
                .put("name", prox?.name ?: ""))
        done("pass", data, emptyList())
    }

    override fun stop() {
        handler.removeCallbacksAndMessages(null)
        sm.unregisterListener(this)
    }
}
