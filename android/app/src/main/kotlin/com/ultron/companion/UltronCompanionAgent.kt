package com.ultron.companion

import android.Manifest
import android.app.Service
import android.content.Context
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

    companion object {
        var instance: UltronCompanionAgent? = null
        var chatListener: ChatListener? = null

        interface ChatListener {
            fun onStateChanged(state: String)
            fun onChatMessageReceived(role: String, text: String)
            fun onChatHistoryReceived(historyJson: String)
        }
    }

    override fun onCreate() {
        super.onCreate()
        instance = this
        Log.i(TAG, "Ultron Android Companion Agent Service Initialized.")
        createNotificationChannel()
        startForegroundService()
    }

    private fun createNotificationChannel() {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            val name = "NEXUS"
            val descriptionText = "Keeps connection alive with NEXUS server"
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
            .setContentTitle("NEXUS")
            .setContentText("NEXUS Agent Active")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setPriority(androidx.core.app.NotificationCompat.PRIORITY_LOW)
            .build()
            
        startForeground(NOTIFICATION_ID, notification)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        Log.i(TAG, "onStartCommand triggered. Reconnecting to server...")
        connectToUltronServer()
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? {
        return null
    }

    private fun connectToUltronServer() {
        // Retrieve server IP from local preferences dynamically
        val sharedPrefs = getSharedPreferences("ultron_prefs", Context.MODE_PRIVATE)
        val serverIp = sharedPrefs.getString("server_ip", "127.0.0.1") ?: "127.0.0.1"
        
        // Close existing connection to prevent leaks
        val oldWebSocket = webSocket
        webSocket = null
        try {
            oldWebSocket?.close(1000, "Reconnecting to new IP")
        } catch (e: Exception) {
            // Safe to ignore
        }

        Log.d(TAG, "Connecting to Ultron WebSocket server at ws://$serverIp:3000/phone")
        val request = Request.Builder()
            .url("ws://$serverIp:3000/phone")
            .build()

        val listener = object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                Log.d(TAG, "WebSocket Connection Established.")
                chatListener?.onStateChanged("READY")
                sendAck("system", "CONNECTED", "Linked with NEXUS Personal AI Engine.")
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                Log.d(TAG, "Received message: $text")
                handleIncomingCommand(text)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                Log.w(TAG, "Connection closed: $reason")
                chatListener?.onStateChanged("OFFLINE")
                if (webSocket === this@UltronCompanionAgent.webSocket) {
                    retryConnection()
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.e(TAG, "Connection failure: ${t.message}")
                chatListener?.onStateChanged("OFFLINE")
                if (webSocket === this@UltronCompanionAgent.webSocket) {
                    retryConnection()
                }
            }
        }

        webSocket = client.newWebSocket(request, listener)
    }

    fun isConnected(): Boolean {
        return webSocket != null
    }

    fun sendChatQuery(queryText: String) {
        if (webSocket == null) {
            chatListener?.onStateChanged("OFFLINE")
            return
        }
        val payload = JSONObject().apply {
            put("type", "chat_query")
            put("msgId", System.currentTimeMillis().toString())
            put("text", queryText)
        }
        webSocket?.send(payload.toString())
    }

    private fun retryConnection() {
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
            val type = json.optString("type")

            if (type == "welcome" || type == "chat_status") {
                val state = json.optString("state", "READY")
                chatListener?.onStateChanged(state)
                return
            } else if (type == "chat_response") {
                val reply = json.optString("reply")
                val state = json.optString("state", "READY")
                chatListener?.onChatMessageReceived("assistant", reply)
                chatListener?.onStateChanged(state)
                return
            } else if (type == "chat_history") {
                val historyArray = json.optJSONArray("history")
                val historyStr = historyArray?.toString() ?: "[]"
                chatListener?.onChatHistoryReceived(historyStr)
                return
            }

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
                        setType("image/*")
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
                "SEARCH" -> {
                    val query = parameters.optString("query", "")
                    executeSearch(msgId, query)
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

    private fun executeSearch(msgId: String, query: String) {
        if (query.isEmpty()) {
            sendError(msgId, "Cannot search: empty query.")
            return
        }
        val intent = Intent(Intent.ACTION_WEB_SEARCH).apply {
            putExtra(android.app.SearchManager.QUERY, query)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        try {
            startActivity(intent)
            sendAck(msgId, "success", "Searching for '$query' on phone.")
        } catch (e: Exception) {
            val browserIntent = Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/search?q=" + Uri.encode(query))).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            }
            startActivity(browserIntent)
            sendAck(msgId, "success", "Opened web search for '$query'.")
        }
    }

    private fun executeMediaPlay(msgId: String, query: String) {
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
