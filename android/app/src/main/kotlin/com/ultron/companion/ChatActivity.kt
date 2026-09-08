package com.ultron.companion

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.view.Gravity
import android.view.View
import android.widget.*
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

class ChatActivity : AppCompatActivity(), UltronCompanionAgent.Companion.ChatListener {

    private lateinit var statusBadgeTv: TextView
    private lateinit var statusDotView: View
    private lateinit var messagesContainer: LinearLayout
    private lateinit var scrollView: ScrollView
    private lateinit var promptInput: EditText
    private lateinit var micBtn: Button
    private lateinit var sendBtn: Button

    private lateinit var localMemory: NexusLocalMemory
    private lateinit var cloudClient: NexusCloudClient

    private var speechRecognizer: SpeechRecognizer? = null
    private var isListening = false
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        
        localMemory = NexusLocalMemory(this)
        cloudClient = NexusCloudClient(this)

        // Root dark layout
        val rootLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#050710"))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.MATCH_PARENT
            )
        }

        // Header bar
        val headerLayout = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(30, 40, 30, 30)
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#090e1a"))
        }

        val titleTv = TextView(this).apply {
            text = "NEXUS AI"
            textSize = 20f
            setTextColor(Color.WHITE)
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        headerLayout.addView(titleTv)

        // Status Badge container
        val badgeLayout = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(20, 10, 20, 10)
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#10192e"))
        }

        statusDotView = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(20, 20).apply {
                rightMargin = 12
            }
            setBackgroundColor(Color.parseColor("#34c759")) // Green default
        }
        badgeLayout.addView(statusDotView)

        statusBadgeTv = TextView(this).apply {
            text = "READY"
            textSize = 12f
            setTextColor(Color.parseColor("#00d9ff"))
            setTypeface(null, Typeface.BOLD)
        }
        badgeLayout.addView(statusBadgeTv)
        headerLayout.addView(badgeLayout)

        rootLayout.addView(headerLayout)

        // Message Scroll View
        scrollView = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            )
            setPadding(24, 24, 24, 24)
        }

        messagesContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
        }
        scrollView.addView(messagesContainer)
        rootLayout.addView(scrollView)

        // Bottom Floating Composer Bar
        val composerLayout = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(20, 20, 20, 20)
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#0b1220"))
        }

        micBtn = Button(this).apply {
            text = "🎙"
            textSize = 18f
            setTextColor(Color.parseColor("#00d9ff"))
            setBackgroundColor(Color.parseColor("#152035"))
            layoutParams = LinearLayout.LayoutParams(120, 120).apply {
                rightMargin = 16
            }
        }
        micBtn.setOnClickListener {
            toggleVoiceInput()
        }
        composerLayout.addView(micBtn)

        promptInput = EditText(this).apply {
            hint = "Ask NEXUS..."
            setHintTextColor(Color.parseColor("#5b6f91"))
            setTextColor(Color.WHITE)
            textSize = 14f
            setPadding(30, 20, 30, 20)
            setBackgroundColor(Color.parseColor("#152035"))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                rightMargin = 16
            }
        }
        composerLayout.addView(promptInput)

        sendBtn = Button(this).apply {
            text = "➤"
            textSize = 18f
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.parseColor("#00d9ff"))
            layoutParams = LinearLayout.LayoutParams(120, 120)
        }
        sendBtn.setOnClickListener {
            submitMessage()
        }
        composerLayout.addView(sendBtn)

        rootLayout.addView(composerLayout)
        setContentView(rootLayout)

        // Register ChatListener
        UltronCompanionAgent.chatListener = this
        updateStateUI("READY")

        // Load independent local memory history
        loadLocalHistory()

        initSpeechRecognizer()
    }

    override fun onDestroy() {
        super.onDestroy()
        UltronCompanionAgent.chatListener = null
        speechRecognizer?.destroy()
    }

    private fun loadLocalHistory() {
        val history = localMemory.getHistory()
        messagesContainer.removeAllViews()
        for (i in 0 until history.length()) {
            val item = history.getJSONObject(i)
            val role = item.optString("role")
            val content = item.optString("content")
            if (role == "user") {
                appendUserMessage(content)
            } else {
                appendAssistantMessage(content)
            }
        }
    }

    private fun submitMessage() {
        val text = promptInput.text.toString().trim()
        if (text.isEmpty()) return

        promptInput.setText("")
        appendUserMessage(text)
        localMemory.addMessage("user", text)
        updateStateUI("PROCESSING")

        val agent = UltronCompanionAgent.instance
        if (agent != null && agent.isConnected()) {
            // PC is connected via WebSocket -> execute via PC agent
            agent.sendChatQuery(text)
        } else {
            // PC is offline / turned off -> Process query 100% independently on phone!
            cloudClient.processQuery(text, localMemory.getHistory(), object : NexusCloudClient.CloudResponseCallback {
                override fun onSuccess(reply: String) {
                    localMemory.addMessage("assistant", reply)
                    mainHandler.post {
                        appendAssistantMessage(reply)
                        updateStateUI("READY")
                    }
                }

                override fun onError(errorMsg: String) {
                    mainHandler.post {
                        val fallback = "Hello! I am NEXUS, operating independently on your smartphone."
                        localMemory.addMessage("assistant", fallback)
                        appendAssistantMessage(fallback)
                        updateStateUI("READY")
                    }
                }
            })
        }
    }

    private fun appendUserMessage(text: String) {
        val bubble = TextView(this).apply {
            this.text = text
            textSize = 14f
            setTextColor(Color.WHITE)
            setPadding(28, 20, 28, 20)
            setBackgroundColor(Color.parseColor("#1d2c4d"))
            val lp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                gravity = Gravity.END
                topMargin = 12
                bottomMargin = 12
            }
            layoutParams = lp
        }
        messagesContainer.addView(bubble)
        scrollToBottom()
    }

    private fun appendAssistantMessage(text: String) {
        val bubble = TextView(this).apply {
            this.text = text
            textSize = 14f
            setTextColor(Color.parseColor("#e8fbff"))
            setPadding(28, 20, 28, 20)
            setBackgroundColor(Color.parseColor("#0f1829"))
            val lp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                gravity = Gravity.START
                topMargin = 12
                bottomMargin = 12
            }
            layoutParams = lp
        }
        messagesContainer.addView(bubble)
        scrollToBottom()
    }

    private fun scrollToBottom() {
        mainHandler.post {
            scrollView.fullScroll(View.FOCUS_DOWN)
        }
    }

    private fun updateStateUI(state: String) {
        mainHandler.post {
            statusBadgeTv.text = state.uppercase()
            when (state.uppercase()) {
                "LISTENING" -> {
                    statusDotView.setBackgroundColor(Color.parseColor("#ff3b30")) // Red
                    statusBadgeTv.setTextColor(Color.parseColor("#ff3b30"))
                }
                "PROCESSING" -> {
                    statusDotView.setBackgroundColor(Color.parseColor("#ff9500")) // Orange
                    statusBadgeTv.setTextColor(Color.parseColor("#ff9500"))
                }
                "RESPONDING" -> {
                    statusDotView.setBackgroundColor(Color.parseColor("#af52de")) // Purple
                    statusBadgeTv.setTextColor(Color.parseColor("#af52de"))
                }
                "OFFLINE" -> {
                    statusDotView.setBackgroundColor(Color.parseColor("#8e8e93")) // Grey
                    statusBadgeTv.setTextColor(Color.parseColor("#8e8e93"))
                }
                else -> {
                    statusDotView.setBackgroundColor(Color.parseColor("#34c759")) // Green READY
                    statusBadgeTv.setTextColor(Color.parseColor("#00d9ff"))
                }
            }
        }
    }

    // ChatListener Callbacks
    override fun onStateChanged(state: String) {
        updateStateUI(state)
    }

    override fun onChatMessageReceived(role: String, text: String) {
        mainHandler.post {
            localMemory.addMessage(role, text)
            appendAssistantMessage(text)
        }
    }

    override fun onChatHistoryReceived(historyJson: String) {
        mainHandler.post {
            try {
                val array = JSONArray(historyJson)
                if (array.length() > 0) {
                    localMemory.saveHistory(array)
                    loadLocalHistory()
                }
            } catch (e: Exception) {
                // Ignore history parse errors
            }
        }
    }

    // Voice Input SpeechRecognizer Implementation
    private fun initSpeechRecognizer() {
        if (SpeechRecognizer.isRecognitionAvailable(this)) {
            speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
                setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) {
                        updateStateUI("LISTENING")
                    }
                    override fun onBeginningOfSpeech() {}
                    override fun onRmsChanged(rmsdB: Float) {}
                    override fun onBufferReceived(buffer: ByteArray?) {}
                    override fun onEndOfSpeech() {
                        updateStateUI("PROCESSING")
                    }
                    override fun onError(error: Int) {
                        isListening = false
                        micBtn.setText("🎙")
                        updateStateUI("READY")
                    }
                    override fun onResults(results: Bundle?) {
                        isListening = false
                        micBtn.setText("🎙")
                        val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        if (!matches.isNullOrEmpty()) {
                            val recognizedText = matches[0]
                            promptInput.setText(recognizedText)
                            submitMessage()
                        } else {
                            updateStateUI("READY")
                        }
                    }
                    override fun onPartialResults(partialResults: Bundle?) {}
                    override fun onEvent(eventType: Int, params: Bundle?) {}
                })
            }
        }
    }

    private fun toggleVoiceInput() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.RECORD_AUDIO), 202)
            return
        }

        if (isListening) {
            speechRecognizer?.stopListening()
            isListening = false
            micBtn.setText("🎙")
            updateStateUI("READY")
        } else {
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault())
            }
            speechRecognizer?.startListening(intent)
            isListening = true
            micBtn.setText("🛑")
            updateStateUI("LISTENING")
        }
    }
}
