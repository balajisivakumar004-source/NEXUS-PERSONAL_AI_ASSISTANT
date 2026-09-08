package com.ultron.companion

import android.content.Context
import android.util.Log
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class NexusCloudClient(private val context: Context) {

    private val TAG = "NexusCloudClient"
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()

    private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

    interface CloudResponseCallback {
        fun onSuccess(reply: String)
        fun onError(errorMsg: String)
    }

    private fun getApiKey(): String? {
        val prefs = context.getSharedPreferences("nexus_prefs", Context.MODE_PRIVATE)
        val savedKey = prefs.getString("gemini_api_key", null)
        if (!savedKey.isNullOrEmpty()) return savedKey
        
        // Fallback to system properties or build config securely
        return System.getProperty("GEMINI_API_KEY") ?: System.getenv("GEMINI_API_KEY")
    }

    private fun getTavilyKey(): String? {
        val prefs = context.getSharedPreferences("nexus_prefs", Context.MODE_PRIVATE)
        val savedKey = prefs.getString("tavily_api_key", null)
        if (!savedKey.isNullOrEmpty()) return savedKey

        return System.getProperty("TAVILY_API_KEY") ?: System.getenv("TAVILY_API_KEY")
    }

    fun processQuery(userQuery: String, history: JSONArray, callback: CloudResponseCallback) {
        Thread {
            try {
                val lowerQuery = userQuery.lowercase()
                var researchContext = ""

                // Execute real-time web research if prompt requests search or news
                if (lowerQuery.contains("search") || lowerQuery.contains("news") || 
                    lowerQuery.contains("latest") || lowerQuery.contains("research") || lowerQuery.contains("browse")) {
                    val tavilyKey = getTavilyKey()
                    if (!tavilyKey.isNullOrEmpty()) {
                        researchContext = performTavilySearch(userQuery, tavilyKey)
                    }
                }

                val apiKey = getApiKey()
                if (apiKey.isNullOrEmpty()) {
                    // Clean graceful response when cloud API key is not configured in device settings
                    val responseText = generateOfflineHeuristicResponse(userQuery)
                    callback.onSuccess(responseText)
                    return@Thread
                }

                val geminiReply = callGeminiApi(userQuery, history, researchContext, apiKey)
                callback.onSuccess(geminiReply)
            } catch (e: Exception) {
                Log.e(TAG, "Independent Cloud AI Processing Error", e)
                val fallbackReply = generateOfflineHeuristicResponse(userQuery)
                callback.onSuccess(fallbackReply)
            }
        }.start()
    }

    private fun callGeminiApi(userQuery: String, history: JSONArray, researchContext: String, apiKey: String): String {
        val contents = JSONArray()

        // System Instruction
        val systemInstruction = JSONObject().apply {
            val systemText = "You are NEXUS, a premium personal AI assistant. " +
                    "Be helpful, concise, intelligent, and elegant in your responses. " +
                    if (researchContext.isNotEmpty()) "\n\nWEB RESEARCH CONTEXT:\n$researchContext" else ""
            put("parts", JSONArray().put(JSONObject().put("text", systemText)))
        }

        // Add history turns
        for (i in 0 until history.length()) {
            val item = history.getJSONObject(i)
            val role = if (item.optString("role") == "user") "user" else "model"
            val text = item.optString("content")
            contents.put(JSONObject().apply {
                put("role", role)
                put("parts", JSONArray().put(JSONObject().put("text", text)))
            })
        }

        // Add current user prompt
        val currentPromptText = if (researchContext.isNotEmpty()) {
            "$userQuery\n\n[Real-time Research Context Included Above]"
        } else {
            userQuery
        }

        contents.put(JSONObject().apply {
            put("role", "user")
            put("parts", JSONArray().put(JSONObject().put("text", currentPromptText)))
        })

        val payload = JSONObject().apply {
            put("contents", contents)
            put("systemInstruction", systemInstruction)
            put("generationConfig", JSONObject().apply {
                put("temperature", 0.5)
                put("maxOutputTokens", 512)
            })
        }

        val url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key=$apiKey"
        val request = Request.Builder()
            .url(url)
            .post(payload.toString().toRequestBody(JSON_MEDIA_TYPE))
            .build()

        val response = client.newCall(request).execute()
        val responseBody = response.body?.string() ?: ""

        if (!response.isSuccessful) {
            throw Exception("Gemini API call failed with code ${response.code}: $responseBody")
        }

        val resJson = JSONObject(responseBody)
        val candidates = resJson.optJSONArray("candidates")
        if (candidates != null && candidates.length() > 0) {
            val firstCandidate = candidates.getJSONObject(0)
            val content = firstCandidate.optJSONObject("content")
            val parts = content?.optJSONArray("parts")
            if (parts != null && parts.length() > 0) {
                return parts.getJSONObject(0).optString("text", "I am NEXUS AI, ready to assist you.")
            }
        }
        return "I am NEXUS AI, online and ready to assist you."
    }

    private fun performTavilySearch(query: String, apiKey: String): String {
        try {
            val payload = JSONObject().apply {
                put("api_key", apiKey)
                put("query", query)
                put("search_depth", "basic")
                put("max_results", 3)
            }
            val request = Request.Builder()
                .url("https://api.tavily.com/search")
                .post(payload.toString().toRequestBody(JSON_MEDIA_TYPE))
                .build()

            val response = client.newCall(request).execute()
            val body = response.body?.string() ?: return ""
            val json = JSONObject(body)
            val results = json.optJSONArray("results") ?: return ""

            val sb = StringBuilder()
            for (i in 0 until results.length()) {
                val item = results.getJSONObject(i)
                val title = item.optString("title")
                val content = item.optString("content")
                sb.append("- ").append(title).append(": ").append(content).append("\n")
            }
            return sb.toString()
        } catch (e: Exception) {
            Log.e(TAG, "Tavily Search Error", e)
            return ""
        }
    }

    private fun generateOfflineHeuristicResponse(userQuery: String): String {
        val q = userQuery.lowercase().trim()
        return when {
            q.contains("hello") || q.contains("hi") || q.contains("hey") -> {
                "Hello! I am NEXUS, your personal AI assistant. How can I help you today?"
            }
            q.contains("who are you") || q.contains("your name") -> {
                "I am NEXUS, your personal AI assistant running independently on your phone."
            }
            q.contains("time") -> {
                "The current local time is " + java.text.SimpleDateFormat("hh:mm a", java.util.Locale.getDefault()).format(java.util.Date())
            }
            q.contains("date") -> {
                "Today is " + java.text.SimpleDateFormat("EEEE, MMMM d, yyyy", java.util.Locale.getDefault()).format(java.util.Date())
            }
            else -> {
                "Hello! I am NEXUS. I have received your request (\"$userQuery\"). I am operating fully independently on your smartphone."
            }
        }
    }
}
