package org.zerosystems.steamvault

import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.net.URL
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private val executor = Executors.newCachedThreadPool()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        webView = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0A0E17"))
            webViewClient = WebViewClient()
            webChromeClient = WebChromeClient()
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                allowFileAccess = true
                mediaPlaybackRequiresUserGesture = false
                mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                cacheMode = WebSettings.LOAD_DEFAULT
            }
            addJavascriptInterface(SteamVaultBridge(), "SteamVaultAndroid")
        }

        setContentView(webView)
        webView.loadUrl("file:///android_asset/index.html")

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                webView.evaluateJavascript(
                    "(function(){ return window.__svHandleBack ? window.__svHandleBack() : false; })()"
                ) { result ->
                    if (result != "true") {
                        isEnabled = false
                        onBackPressedDispatcher.onBackPressed()
                    }
                }
            }
        })
    }

    override fun onDestroy() {
        executor.shutdownNow()
        webView.destroy()
        super.onDestroy()
    }

    private fun deliverCallback(callbackId: String, payloadJson: String) {
        val quotedId = JSONObject.quote(callbackId)
        val quotedPayload = JSONObject.quote(payloadJson)
        runOnUiThread {
            webView.evaluateJavascript(
                "window.__svBridgeCallback && window.__svBridgeCallback($quotedId, $quotedPayload);",
                null
            )
        }
    }

    private fun showToast(msg: String) {
        runOnUiThread {
            Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
        }
    }

    inner class SteamVaultBridge {

        @JavascriptInterface
        fun getAppVersion(): String = "1.2.0"

        @JavascriptInterface
        fun scanLanPeers(callbackId: String) {
            executor.execute {
                val found = LinkedHashMap<String, JSONObject>()
                val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
                val lock = wifi?.createMulticastLock("SteamVaultDiscovery")?.apply {
                    setReferenceCounted(true)
                    try {
                        acquire()
                    } catch (_: Exception) {
                    }
                }

                var socket: DatagramSocket? = null
                try {
                    socket = DatagramSocket().apply {
                        broadcast = true
                        soTimeout = 300
                    }

                    val probeBytes = "STEAMVAULT_DISCOVER_V1".toByteArray(Charsets.UTF_8)
                    val targets = LinkedHashSet<InetAddress>()
                    targets.add(InetAddress.getByName("255.255.255.255"))

                    try {
                        val interfaces = NetworkInterface.getNetworkInterfaces()
                        while (interfaces.hasMoreElements()) {
                            val iface = interfaces.nextElement()
                            if (!iface.isUp || iface.isLoopback) continue
                            for (addr in iface.interfaceAddresses) {
                                addr.broadcast?.let { targets.add(it) }
                            }
                        }
                    } catch (_: Exception) {
                    }

                    for (target in targets) {
                        try {
                            socket.send(DatagramPacket(probeBytes, probeBytes.size, target, 47654))
                        } catch (_: Exception) {
                        }
                    }

                    val deadline = System.currentTimeMillis() + 1800L
                    val buf = ByteArray(4096)
                    while (System.currentTimeMillis() < deadline) {
                        try {
                            val packet = DatagramPacket(buf, buf.size)
                            socket.receive(packet)
                            val ip = packet.address?.hostAddress ?: continue
                            if (ip.startsWith("127.")) continue
                            val text = String(packet.data, 0, packet.length, Charsets.UTF_8)
                            val info = JSONObject(text)
                            val port = info.optInt("port", 8766)
                            val url = "http://$ip:$port"
                            val peer = JSONObject().apply {
                                put("name", info.optString("device_name", "SteamVault ($ip)"))
                                put("ip", ip)
                                put("port", port)
                                put("url", url)
                                put("platform", info.optString("platform", ""))
                                put("require_pin", info.optBoolean("require_pin", false))
                            }
                            found[url] = peer
                        } catch (_: SocketTimeoutException) {
                            continue
                        } catch (_: Exception) {
                            continue
                        }
                    }
                } catch (_: Exception) {
                } finally {
                    try {
                        socket?.close()
                    } catch (_: Exception) {
                    }
                    try {
                        if (lock?.isHeld == true) lock.release()
                    } catch (_: Exception) {
                    }
                }

                val arr = JSONArray()
                for (peer in found.values) arr.put(peer)
                deliverCallback(callbackId, arr.toString())
            }
        }

        @JavascriptInterface
        fun httpGet(callbackId: String, urlStr: String, pin: String) {
            executor.execute {
                val res = JSONObject()
                var conn: HttpURLConnection? = null
                try {
                    conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"
                        connectTimeout = 5000
                        readTimeout = 15000
                        instanceFollowRedirects = true
                        if (pin.isNotBlank()) {
                            setRequestProperty("X-SteamVault-Pin", pin.trim())
                        }
                    }
                    val code = conn.responseCode
                    val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                    val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
                    res.put("status", code)
                    res.put("body", body)
                } catch (e: Exception) {
                    res.put("status", 0)
                    res.put("error", e.message ?: "Connection failed")
                } finally {
                    conn?.disconnect()
                }
                deliverCallback(callbackId, res.toString())
            }
        }

        @JavascriptInterface
        fun saveMedia(callbackId: String, urlStr: String, filename: String, mimeType: String, pin: String) {
            executor.execute {
                val res = JSONObject()
                var conn: HttpURLConnection? = null
                try {
                    conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"
                        connectTimeout = 8000
                        readTimeout = 60000
                        if (pin.isNotBlank()) {
                            setRequestProperty("X-SteamVault-Pin", pin.trim())
                        }
                    }
                    val code = conn.responseCode
                    if (code !in 200..299) {
                        throw IllegalStateException("Server returned HTTP $code")
                    }

                    val safeName = filename.replace(Regex("[^a-zA-Z0-9._-]"), "_")
                    val isVideo = mimeType.startsWith("video/")

                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        val collection = if (isVideo) {
                            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                        } else {
                            MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                        }
                        val relDir = if (isVideo) {
                            "${Environment.DIRECTORY_MOVIES}/SteamVault"
                        } else {
                            "${Environment.DIRECTORY_PICTURES}/SteamVault"
                        }
                        val values = ContentValues().apply {
                            put(MediaStore.MediaColumns.DISPLAY_NAME, safeName)
                            put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
                            put(MediaStore.MediaColumns.RELATIVE_PATH, relDir)
                            put(MediaStore.MediaColumns.IS_PENDING, 1)
                        }
                        val uri = contentResolver.insert(collection, values)
                            ?: throw IllegalStateException("Could not create MediaStore entry")
                        contentResolver.openOutputStream(uri)?.use { out ->
                            conn.inputStream.use { it.copyTo(out) }
                        }
                        values.clear()
                        values.put(MediaStore.MediaColumns.IS_PENDING, 0)
                        contentResolver.update(uri, values, null, null)
                        val folderLabel = if (isVideo) "Movies/SteamVault" else "Pictures/SteamVault"
                        res.put("ok", true)
                        res.put("message", "Saved to $folderLabel")
                        showToast("Saved to $folderLabel")
                    } else {
                        val dir = File(
                            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                            "SteamVault"
                        )
                        dir.mkdirs()
                        val outFile = File(dir, safeName)
                        FileOutputStream(outFile).use { out ->
                            conn.inputStream.use { it.copyTo(out) }
                        }
                        res.put("ok", true)
                        res.put("message", "Saved to Downloads/SteamVault")
                        showToast("Saved to Downloads/SteamVault")
                    }
                } catch (e: Exception) {
                    res.put("ok", false)
                    res.put("error", e.message ?: "Save failed")
                    showToast("Save failed: ${e.message ?: "error"}")
                } finally {
                    conn?.disconnect()
                }
                deliverCallback(callbackId, res.toString())
            }
        }

        @JavascriptInterface
        fun shareMedia(callbackId: String, urlStr: String, filename: String, mimeType: String, pin: String) {
            executor.execute {
                val res = JSONObject()
                var conn: HttpURLConnection? = null
                try {
                    conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"
                        connectTimeout = 8000
                        readTimeout = 60000
                        if (pin.isNotBlank()) {
                            setRequestProperty("X-SteamVault-Pin", pin.trim())
                        }
                    }
                    val code = conn.responseCode
                    if (code !in 200..299) {
                        throw IllegalStateException("Server returned HTTP $code")
                    }

                    val safeName = filename.replace(Regex("[^a-zA-Z0-9._-]"), "_")
                    val shareDir = File(cacheDir, "shared").apply { mkdirs() }
                    val file = File(shareDir, safeName)
                    FileOutputStream(file).use { out ->
                        conn.inputStream.use { it.copyTo(out) }
                    }

                    val uri = FileProvider.getUriForFile(
                        this@MainActivity,
                        "${applicationContext.packageName}.fileprovider",
                        file
                    )
                    val intent = Intent(Intent.ACTION_SEND).apply {
                        type = mimeType
                        putExtra(Intent.EXTRA_STREAM, uri)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    runOnUiThread {
                        startActivity(Intent.createChooser(intent, "Share via"))
                    }
                    res.put("ok", true)
                } catch (e: Exception) {
                    res.put("ok", false)
                    res.put("error", e.message ?: "Share failed")
                    showToast("Share failed: ${e.message ?: "error"}")
                } finally {
                    conn?.disconnect()
                }
                deliverCallback(callbackId, res.toString())
            }
        }
    }
}
