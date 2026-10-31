package so.mofix.helper.tests

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.CaptureResult
import android.hardware.camera2.TotalCaptureResult
import android.media.Image
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.SystemClock
import android.util.Size
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs

/**
 * Opens every camera (or only back/front), streams small YUV frames into an
 * ImageReader (nothing is saved), triggers autofocus and times the lock.
 * data: {cameras: [{id, facing, opened, captured, frames, focus_ms,
 *                   af_locked, mean_luma 0-255, error}]}
 */
class CameraTest(private val act: Activity, private val facing: String) : HelperTest {
    private val manager = act.getSystemService(Context.CAMERA_SERVICE) as CameraManager
    private val main = Handler(Looper.getMainLooper())
    private val thread = HandlerThread("mofix-camera").apply { start() }
    private val bg = Handler(thread.looper)
    private val results = JSONArray()
    private lateinit var done: Done
    private lateinit var ui: Ui.Screen
    private var ids: List<String> = emptyList()
    private var stopped = false

    private var camera: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var reader: ImageReader? = null

    override fun start(done: Done) {
        this.done = done
        ui = Ui.screen(act, "Kamarada", "U jeedi kamarada meel iftiin leh.\nHa daboolin lens-ka.")
        act.setContentView(ui.root)
        if (act.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            done("skip", JSONObject().put("cameras", results),
                listOf("CAMERA permission lama siin (ku rakib: adb install -g)"))
            return
        }
        ids = try {
            manager.cameraIdList.filter { facing == "all" || facingOf(it) == facing }
        } catch (e: Exception) {
            done("fail", JSONObject().put("cameras", results), listOf("cameraIdList: $e"))
            return
        }
        next(0)
    }

    private fun facingOf(id: String): String =
        when (manager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING)) {
            CameraCharacteristics.LENS_FACING_BACK -> "back"
            CameraCharacteristics.LENS_FACING_FRONT -> "front"
            else -> "external"
        }

    private fun next(i: Int) {
        if (stopped) return
        if (i >= ids.size) {
            done("pass", JSONObject().put("cameras", results), emptyList())
            return
        }
        val id = ids[i]
        ui.status.text = "Kamarad ${i + 1} / ${ids.size}  ·  ${facingOf(id)} #$id"
        testOne(id) { entry ->
            results.put(entry)
            next(i + 1)
        }
    }

    private fun testOne(id: String, onDone: (JSONObject) -> Unit) {
        val entry = JSONObject()
            .put("id", id).put("facing", facingOf(id))
            .put("opened", false).put("captured", false).put("frames", 0)
            .put("focus_ms", 0).put("af_locked", false).put("mean_luma", 0).put("error", "")
        var finished = false
        var frames = 0
        var luma = 0.0
        var afStart = 0L
        var afDone = false

        fun end(error: String = "") {                      // runs on bg
            if (finished) return
            finished = true
            if (error.isNotEmpty() && entry.optString("error").isEmpty()) entry.put("error", error)
            entry.put("frames", frames).put("captured", frames > 0)
                .put("mean_luma", Math.round(luma))
            closeCamera()
            main.post { onDone(entry) }
        }
        bg.postDelayed({ end("timeout") }, 10_000)        // per-camera guard

        val chars = manager.getCameraCharacteristics(id)
        val afModes = chars.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES) ?: IntArray(0)
        val hasAf = afModes.contains(CaptureRequest.CONTROL_AF_MODE_AUTO) &&
            (chars.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE) ?: 0f) > 0f
        val size = pickSize(chars)

        val captureCb = object : CameraCaptureSession.CaptureCallback() {
            override fun onCaptureCompleted(s: CameraCaptureSession, r: CaptureRequest,
                                            result: TotalCaptureResult) {
                if (afStart == 0L || afDone) return
                val st = result.get(CaptureResult.CONTROL_AF_STATE)
                if (st == CaptureResult.CONTROL_AF_STATE_FOCUSED_LOCKED ||
                    st == CaptureResult.CONTROL_AF_STATE_NOT_FOCUSED_LOCKED) {
                    afDone = true
                    entry.put("focus_ms", SystemClock.elapsedRealtime() - afStart)
                        .put("af_locked", st == CaptureResult.CONTROL_AF_STATE_FOCUSED_LOCKED)
                    bg.postDelayed({ end() }, 400)          // a few frames after focus
                }
            }
        }

        try {
            manager.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(cam: CameraDevice) {
                    camera = cam
                    entry.put("opened", true)
                    val rd = ImageReader.newInstance(size.width, size.height,
                        ImageFormat.YUV_420_888, 3)
                    reader = rd
                    rd.setOnImageAvailableListener({ r ->
                        val img = r.acquireLatestImage() ?: return@setOnImageAvailableListener
                        luma = meanLuma(img)
                        frames++
                        img.close()
                    }, bg)
                    @Suppress("DEPRECATION")
                    cam.createCaptureSession(listOf(rd.surface),
                        object : CameraCaptureSession.StateCallback() {
                            override fun onConfigured(s: CameraCaptureSession) {
                                session = s
                                val req = cam.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                                    addTarget(rd.surface)
                                    set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
                                    if (hasAf) set(CaptureRequest.CONTROL_AF_MODE,
                                        CaptureRequest.CONTROL_AF_MODE_AUTO)
                                }
                                try {
                                    s.setRepeatingRequest(req.build(), captureCb, bg)
                                } catch (e: Exception) {
                                    return end("repeating: $e")
                                }
                                // let exposure settle, then trigger autofocus
                                bg.postDelayed({
                                    if (finished) return@postDelayed
                                    if (!hasAf) return@postDelayed end()   // fixed focus
                                    try {
                                        val trig = cam.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                                            addTarget(rd.surface)
                                            set(CaptureRequest.CONTROL_AF_MODE,
                                                CaptureRequest.CONTROL_AF_MODE_AUTO)
                                            set(CaptureRequest.CONTROL_AF_TRIGGER,
                                                CaptureRequest.CONTROL_AF_TRIGGER_START)
                                        }
                                        afStart = SystemClock.elapsedRealtime()
                                        s.capture(trig.build(), captureCb, bg)
                                    } catch (e: Exception) {
                                        return@postDelayed end("af: $e")
                                    }
                                    bg.postDelayed({            // AF never locked
                                        if (!afDone) {
                                            entry.put("focus_ms", SystemClock.elapsedRealtime() - afStart)
                                            end()
                                        }
                                    }, 5000)
                                }, 1200)
                            }

                            override fun onConfigureFailed(s: CameraCaptureSession) =
                                end("session configure failed")
                        }, bg)
                }

                override fun onDisconnected(cam: CameraDevice) {
                    cam.close()
                    end("disconnected")
                }

                override fun onError(cam: CameraDevice, error: Int) {
                    cam.close()
                    end(when (error) {
                        ERROR_CAMERA_IN_USE -> "CAMERA_IN_USE"
                        ERROR_MAX_CAMERAS_IN_USE -> "MAX_CAMERAS_IN_USE"
                        ERROR_CAMERA_DISABLED -> "CAMERA_DISABLED"
                        ERROR_CAMERA_DEVICE -> "CAMERA_DEVICE"
                        ERROR_CAMERA_SERVICE -> "CAMERA_SERVICE"
                        else -> "CAMERA_ERROR_$error"
                    })
                }
            }, bg)
        } catch (e: Exception) {
            bg.post { end("open: $e") }
        }
    }

    /** The YUV size closest to 640x480 — small, but enough for a luma check. */
    private fun pickSize(chars: CameraCharacteristics): Size {
        val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
        val sizes = map?.getOutputSizes(ImageFormat.YUV_420_888) ?: return Size(640, 480)
        return sizes.minByOrNull { abs(it.width * it.height - 640 * 480) } ?: Size(640, 480)
    }

    private fun meanLuma(img: Image): Double {
        val plane = img.planes[0]
        val buf = plane.buffer
        val rs = plane.rowStride
        val ps = plane.pixelStride
        var sum = 0L
        var n = 0
        var y = 0
        while (y < img.height) {
            var x = 0
            while (x < img.width) {
                val idx = y * rs + x * ps
                if (idx < buf.limit()) {
                    sum += buf.get(idx).toInt() and 0xFF
                    n++
                }
                x += 8
            }
            y += 8
        }
        return if (n > 0) sum.toDouble() / n else 0.0
    }

    private fun closeCamera() {
        try { session?.close() } catch (_: Exception) {}
        try { camera?.close() } catch (_: Exception) {}
        try { reader?.close() } catch (_: Exception) {}
        session = null
        camera = null
        reader = null
    }

    override fun stop() {
        if (stopped) return
        stopped = true
        bg.removeCallbacksAndMessages(null)
        bg.post { closeCamera() }
        thread.quitSafely()
    }
}
