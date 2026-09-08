package com.ultron.companion

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

class NexusLocalMemory(private val context: Context) {

    private val PREFS_NAME = "nexus_phone_memory"
    private val KEY_HISTORY = "conversation_history"

    fun getHistory(): JSONArray {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val jsonStr = prefs.getString(KEY_HISTORY, "[]") ?: "[]"
        return try {
            JSONArray(jsonStr)
        } catch (e: Exception) {
            JSONArray()
        }
    }

    fun addMessage(role: String, content: String) {
        val history = getHistory()
        val item = JSONObject().apply {
            put("role", role)
            put("content", content)
            put("timestamp", System.currentTimeMillis())
        }
        history.put(item)

        // Keep last 20 messages for efficient memory storage
        val trimmed = JSONArray()
        val startIdx = Math.max(0, history.length() - 20)
        for (i in startIdx until history.length()) {
            trimmed.put(history.get(i))
        }

        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_HISTORY, trimmed.toString())
            .apply()
    }

    fun saveHistory(historyArray: JSONArray) {
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_HISTORY, historyArray.toString())
            .apply()
    }

    fun clearHistory() {
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .remove(KEY_HISTORY)
            .apply()
    }
}
