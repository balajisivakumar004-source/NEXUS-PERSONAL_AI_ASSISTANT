package com.ultron.companion

import android.Manifest
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.IBinder
import android.provider.MediaStore
import android.provider.Settings
import android.util.Log
import androidx.core.content.ContextCompat
import okhttp3.*
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class UltronCompanionAgent : Service() {

    private val TAG = "UltronCompanion"
    private var webSocket: WebSocket? = null
    private val client = OkHttpClient.Builder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    private val CHANNEL_ID = "ultron_companion_channel"
    private val NOTIFICATION_ID = 9999

    override fun onCreate() {
        super.onCreate()
        Log.i(TAG, "Ultron Android Companion Agent Service Initialized.")
        createNotificationChannel()
        startForegroundService()
        connectToUltronServer()
    }

    private fun createNotificationChannel() {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            val name = "Ultron Companion"
            val descriptionText = "Keeps connection alive with Ultron server"
            val importance = android.app.NotificationManager.IMPORTANCE_LOW
            val channel = android.app.NotificationChannel(CHANNEL_ID, name, importance).apply {
                description = descriptionText
            }
            val notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as android.app.NotificationManager
            notificationManager.createNotificationChannel(channel)
        }
    }

    private fun startForegroundService() {
        val builder = if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            androidx.core.app.NotificationCompat.Builder(this, CHANNEL_ID)
        } else {
            androidx.core.app.NotificationCompat.Builder(this)
        }
        
        val notification = builder
            .setContentTitle("Ultron Companion")
            .setContentText("Syncing with laptop console...")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setPriority(androidx.core.app.NotificationCompat.PRIORITY_LOW)
            .build()
            
        startForeground(NOTIFICATION_ID, notification)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? {
        return null
    }

    private fun connectToUltronServer() {
        // Retrieve server IP from local preferences (defaulting to localhost/LAN gateway)
        val serverIp = "127.0.0.1" // Set dynamically in runtime configuration activity
        val oldWebSocket = webSocket
        webSocket = null
        try {
            oldWebSocket?.close(1000, "Reconnecting to new IP")
        } catch (e: Exception) {
            // Safe to ignore
        }

        val request = Request.Builder()
            .url("ws://$serverIp:3000/ws/phone")
            .build()

        val listener = object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                Log.d(TAG, "WebSocket Connection Established.")
                sendAck("system", "CONNECTED", "Linked with Ultron Task Execution Engine.")
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                Log.d(TAG, "Received command: $text")
                handleIncomingCommand(text)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                Log.w(TAG, "Connection closed: $reason")
                if (webSocket === this@UltronCompanionAgent.webSocket) {
                    retryConnection()
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.e(TAG, "Connection failure: ${t.message}")
                if (webSocket === this@UltronCompanionAgent.webSocket) {
                    retryConnection()
                }
            }
        }

        webSocket = client.newWebSocket(request, listener)
    }

    private fun retryConnection() {
        // Wait 5 seconds and attempt re-linking
        Thread {
            try {
                Thread.sleep(5000)
                connectToUltronServer()
            } catch (e: Exception) {
                Log.e(TAG, "Retry failed", e)
            }
        }.start()
    }

    private fun handleIncomingCommand(jsonStr: String) {
        try {
            val json = JSONObject(jsonStr)
            val msgId = json.optString("msgId")
            val action = json.optString("action")
            val parameters = json.optJSONObject("parameters") ?: JSONObject()

            when (action.uppercase()) {
                "OPEN_APP" -> {
                    val appName = parameters.optString("app").lowercase()
                    openApplication(msgId, appName)
                }
                "MEDIA_PLAY" -> {
                    val query = parameters.optString("media_title", "")
                    executeMediaPlay(msgId, query)
                }
                "MEDIA_PAUSE" -> {
                    sendMediaKeyEvent(msgId, 127, "Media Paused")
                }
                "MEDIA_RESUME" -> {
                    sendMediaKeyEvent(msgId, 126, "Media Resumed")
                }
                "MEDIA_NEXT" -> {
                    sendMediaKeyEvent(msgId, 87, "Next Track")
                }
                "MEDIA_PREVIOUS" -> {
                    sendMediaKeyEvent(msgId, 88, "Previous Track")
                }
                "SEARCH" -> {
                    val query = parameters.optString("query")
                    searchQuery(msgId, query)
                }
                "CALL_CONTACT" -> {
                    val contactName = parameters.optString("contact")
                    val phoneNumber = parameters.optString("number")
                    placeCall(msgId, contactName, phoneNumber)
                }
                "OPEN_SETTINGS" -> {
                    val intent = Intent(Settings.ACTION_SETTINGS).apply {
                        flags = Intent.FLAG_ACTIVITY_NEW_TASK
                    }
                    startActivity(intent)
                    sendAck(msgId, "success", "Settings page opened.")
                }
                "OPEN_GALLERY" -> {
                    val intent = Intent(Intent.ACTION_VIEW).apply {
                        type = "image/*"
                        flags = Intent.FLAG_ACTIVITY_NEW_TASK
                    }
                    startActivity(intent)
                    sendAck(msgId, "success", "Gallery opened.")
                }
                "OPEN_CAMERA" -> {
                    val intent = Intent(MediaStore.INTENT_ACTION_VIDEO_CAMERA).apply {
                        flags = Intent.FLAG_ACTIVITY_NEW_TASK
                    }
                    startActivity(intent)
                    sendAck(msgId, "success", "Camera opened.")
                }
                else -> {
                    sendError(msgId, "Unsupported action: $action")
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Command execution failed", e)
        }
    }

    private fun openApplication(msgId: String, appName: String) {
        val pm = packageManager
        
        when (appName.lowercase().trim()) {
            "settings" -> {
                val intent = Intent(Settings.ACTION_SETTINGS).apply {
                    flags = Intent.FLAG_ACTIVITY_NEW_TASK
                }
                startActivity(intent)
                sendAck(msgId, "success", "Settings opened.")
                return
            }
            "camera" -> {
                val intent = Intent(MediaStore.INTENT_ACTION_VIDEO_CAMERA).apply {
                    flags = Intent.FLAG_ACTIVITY_NEW_TASK
                }
                startActivity(intent)
                sendAck(msgId, "success", "Camera opened.")
                return
            }
            "gallery" -> {
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    type = "image/*"
                    flags = Intent.FLAG_ACTIVITY_NEW_TASK
                }
                startActivity(intent)
                sendAck(msgId, "success", "Gallery opened.")
                return
            }
        }

        var matchedPackage: String? = null
        try {
            val packages = pm.getInstalledApplications(PackageManager.GET_META_DATA)
            val cleanAppName = appName.lowercase().trim()
            
            // Fast Path: Check if package name contains application name
            for (appInfo in packages) {
                val pkgName = appInfo.packageName.lowercase()
                if (pkgName.contains(cleanAppName) || cleanAppName.contains(pkgName)) {
                    if (pm.getLaunchIntentForPackage(appInfo.packageName) != null) {
                        matchedPackage = appInfo.packageName
                        break
                    }
                }
            }

            // Slow Path: Fallback to checking application labels
            if (matchedPackage == null) {
                for (appInfo in packages) {
                    val label = pm.getApplicationLabel(appInfo).toString().lowercase().trim()
                    if (label == cleanAppName || label.contains(cleanAppName) || cleanAppName.contains(label)) {
                        if (pm.getLaunchIntentForPackage(appInfo.packageName) != null) {
                            matchedPackage = appInfo.packageName
                            break
                        }
                    }
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to list packages", e)
        }

        if (matchedPackage != null) {
            val intent = pm.getLaunchIntentForPackage(matchedPackage)
            if (intent != null) {
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(intent)
                sendAck(msgId, "success", "Opened application $appName.")
            } else {
                sendError(msgId, "Cannot launch application $appName.")
            }
        } else {
            sendError(msgId, "Application $appName not found on this device.")
        }
    }

    private fun executeMediaPlay(msgId: String, query: String) {
        // Use standard media play from search API
        val intent = Intent(Intent.ACTION_VIEW).apply {
            data = Uri.parse("https://www.youtube.com/results?search_query=" + Uri.encode(query))
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        startActivity(intent)
        sendAck(msgId, "success", "Playing $query on YouTube.")
    }

    private fun sendMediaKeyEvent(msgId: String, keyEventCode: Int, description: String) {
        val intent = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
            putExtra(Intent.EXTRA_KEY_EVENT, android.view.KeyEvent(android.view.KeyEvent.ACTION_DOWN, keyEventCode))
        }
        sendOrderedBroadcast(intent, null)
        
        val intentUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
            putExtra(Intent.EXTRA_KEY_EVENT, android.view.KeyEvent(android.view.KeyEvent.ACTION_UP, keyEventCode))
        }
        sendOrderedBroadcast(intentUp, null)
        sendAck(msgId, "success", description)
    }

    private fun searchQuery(msgId: String, query: String) {
        val intent = Intent(Intent.ACTION_WEB_SEARCH).apply {
            putExtra(SearchManager.QUERY, query)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        startActivity(intent)
        sendAck(msgId, "success", "Searched for $query on device browser.")
    }

    private fun placeCall(msgId: String, contactName: String, phoneNumber: String) {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CALL_PHONE) != PackageManager.PERMISSION_GRANTED) {
            sendError(msgId, "Permission CALL_PHONE is not granted on this device.")
            return
        }

        if (phoneNumber.isNotEmpty()) {
            val intent = Intent(Intent.ACTION_CALL).apply {
                data = Uri.parse("tel:$phoneNumber")
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            }
            startActivity(intent)
            sendAck(msgId, "success", "Calling $contactName ($phoneNumber).")
        } else {
            sendError(msgId, "Cannot place call: missing phone number.")
        }
    }

    private fun sendAck(msgId: String, status: String, result: String) {
        val response = JSONObject().apply {
            put("msgId", msgId)
            put("type", "response")
            put("status", status)
            put("result", result)
        }
        webSocket?.send(response.toString())
    }

    private fun sendError(msgId: String, errorMsg: String) {
        val response = JSONObject().apply {
            put("msgId", msgId)
            put("type", "response")
            put("status", "error")
            put("error", errorMsg)
        }
        webSocket?.send(response.toString())
    }

    override fun onDestroy() {
        super.onDestroy()
        webSocket?.close(1000, "Service destroyed")
    }
}
