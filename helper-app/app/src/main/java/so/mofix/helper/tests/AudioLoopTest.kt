package so.mofix.helper.tests

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * Speaker -> microphone loop. Records 0.5 s of silence (noise floor), then
 * plays a pure tone on the loudspeaker while recording, and measures with
 * Goertzel filters:
 *   detected_hz  strongest frequency 200-8000 Hz while the tone plays
 *   snr_db       tone-bin power while playing vs the same bin in silence
 *   peak_dbfs    loudest sample (clipping check)
 * data: {paths: [{output, input, tone_hz, detected_hz, snr_db, peak_dbfs, source}]}
 */
class AudioLoopTest(private val act: Activity, private val toneHz: Int) : HelperTest {
    private val rate = 44100
    private val main = Handler(Looper.getMainLooper())
    private val am = act.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    @Volatile private var stopped = false
    private var worker: Thread? = null

    override fun start(done: Done) {
        val ui = Ui.screen(act, "Sameecad → makarafoon",
            "Ha hadlin, ha daboolin speaker-ka iyo makarafoonka.\nTijaabadu waa 3 ilbiriqsi.")
        act.setContentView(ui.root)
        if (act.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            done("skip", JSONObject().put("paths", JSONArray()),
                listOf("RECORD_AUDIO permission lama siin (ku rakib: adb install -g)"))
            return
        }
        worker = Thread {
            val (status, data, errors) = try {
                Triple("pass", JSONObject().put("paths", JSONArray().put(measureSpeaker())),
                    emptyList())
            } catch (e: Exception) {
                Triple("fail", JSONObject().put("paths", JSONArray()), listOf("audio: $e"))
            }
            if (!stopped) main.post { done(status, data, errors) }
        }.apply { name = "mofix-audio"; start() }
    }

    @SuppressLint("MissingPermission")    // checked in start()
    private fun measureSpeaker(): JSONObject {
        val silence = rate / 2                 // 0.5 s noise floor
        val toneLen = rate * 3 / 2             // 1.5 s tone
        val total = silence + toneLen + rate / 3

        val unprocessed = am.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"
        val source = if (unprocessed) MediaRecorder.AudioSource.UNPROCESSED
                     else MediaRecorder.AudioSource.VOICE_RECOGNITION   // least processing
        val minBuf = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(source, rate, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, max(minBuf, rate))
        check(rec.state == AudioRecord.STATE_INITIALIZED) { "AudioRecord init failed" }

        val tone = ShortArray(toneLen) { i ->
            val fade = min(1.0, min(i, toneLen - i) / (rate * 0.02))      // 20 ms ramps
            (0.6 * fade * sin(2 * PI * toneHz * i / rate) * Short.MAX_VALUE).toInt().toShort()
        }
        val track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            .setAudioFormat(AudioFormat.Builder()
                .setSampleRate(rate).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setTransferMode(AudioTrack.MODE_STATIC)
            .setBufferSizeInBytes(tone.size * 2)
            .build()
        track.write(tone, 0, tone.size)

        val oldVol = am.getStreamVolume(AudioManager.STREAM_MUSIC)
        val maxVol = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        val buf = ShortArray(total)
        try {
            am.setStreamVolume(AudioManager.STREAM_MUSIC, maxVol * 8 / 10, 0)
            rec.startRecording()
            var n = 0
            var playing = false
            while (n < total && !stopped) {
                val r = rec.read(buf, n, min(2048, total - n))
                if (r <= 0) break
                n += r
                if (!playing && n >= silence) {
                    track.play()
                    playing = true
                }
            }
        } finally {
            try { rec.stop() } catch (_: Exception) {}
            rec.release()
            try { track.stop() } catch (_: Exception) {}
            track.release()
            am.setStreamVolume(AudioManager.STREAM_MUSIC, oldVol, 0)
        }

        val x = DoubleArray(buf.size) { buf[it] / 32768.0 }
        // noise window inside the silence; tone window well after playback
        // started (output latency is usually 50-300 ms)
        val noiseFrom = rate / 20
        val noiseN = rate * 2 / 5
        val toneFrom = silence + rate * 2 / 5
        val toneN = 8192

        val pTone = goertzel(x, toneFrom, toneN, toneHz.toDouble())
        val pNoise = goertzel(x, noiseFrom, noiseN, toneHz.toDouble())
        var bestHz = 0.0
        var bestP = 0.0
        var f = 200.0
        while (f <= 8000.0) {
            val p = goertzel(x, toneFrom, toneN, f)
            if (p > bestP) { bestP = p; bestHz = f }
            f += 5.0
        }
        var rms = 0.0
        for (i in toneFrom until toneFrom + toneN) rms += x[i] * x[i]
        rms = kotlin.math.sqrt(rms / toneN)
        val peak = x.maxOf { abs(it) }

        return JSONObject()
            .put("output", "speaker")
            .put("input", "mic")
            .put("source", if (unprocessed) "unprocessed" else "voice_recognition")
            .put("tone_hz", toneHz)
            .put("detected_hz", if (rms < 1e-4) 0.0 else bestHz)    // silent mic
            .put("snr_db", 10 * log10((pTone + 1e-12) / (pNoise + 1e-12)))
            .put("peak_dbfs", if (peak > 0) 20 * log10(peak) else -120.0)
            .put("rms", rms)
    }

    /** Normalised Goertzel power of frequency f over x[from, from+n). */
    private fun goertzel(x: DoubleArray, from: Int, n: Int, f: Double): Double {
        val k = 2 * cos(2 * PI * f / rate)
        var s1 = 0.0
        var s2 = 0.0
        val end = min(x.size, from + n)
        for (i in from until end) {
            val s = x[i] + k * s1 - s2
            s2 = s1
            s1 = s
        }
        val len = (end - from).coerceAtLeast(1)
        return (s1 * s1 + s2 * s2 - k * s1 * s2) / (len.toDouble() * len)
    }

    override fun stop() {
        stopped = true
    }
}
