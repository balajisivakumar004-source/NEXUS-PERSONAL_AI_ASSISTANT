package com.ultron.companion.ultron_companion

import android.app.SearchManager
import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.database.Cursor
import android.media.AudioManager
import android.net.Uri
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.view.KeyEvent
import android.content.ClipboardManager
import android.content.ClipData
import android.content.ComponentName
import android.text.TextUtils
import androidx.annotation.NonNull
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val CHANNEL = "com.nexus.app/actions"

    override fun configureFlutterEngine(@NonNull flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL).setMethodCallHandler { call, result ->
            when (call.method) {
                "executeAction" -> {
                    val type = call.argument<String>("type") ?: ""
                    val target = call.argument<String>("target") ?: ""
                    val parameters = call.argument<Map<String, Any>>("parameters") ?: emptyMap()
                    val success = executeAndroidAction(type, target, parameters)
                    result.success(success)
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun findPhoneNumberForContact(contactName: String): String? {
        if (contactName.isBlank()) return null
        try {
            val contentResolver: ContentResolver = contentResolver
            val uri = ContactsContract.CommonDataKinds.Phone.CONTENT_URI
            val projection = arrayOf(
                ContactsContract.CommonDataKinds.Phone.NUMBER,
                ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME
            )

            val cursor: Cursor? = contentResolver.query(uri, projection, null, null, null)
            cursor?.use {
                val numberIdx = it.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)
                val nameIdx = it.getColumnIndex(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)

                val cleanTarget = contactName.lowercase()
                    .replace("send", "")
                    .replace("whatsapp", "")
                    .replace("message", "")
                    .replace("text", "")
                    .replace("to", "")
                    .replace("saying", "")
                    .trim()

                val searchTokens = cleanTarget.split(Regex("\\s+")).filter { t -> t.isNotBlank() }
                var bestMatch: String? = null

                while (it.moveToNext()) {
                    if (nameIdx != -1 && numberIdx != -1) {
                        val displayName = (it.getString(nameIdx) ?: "").lowercase().trim()
                        val number = it.getString(numberIdx) ?: ""

                        if (displayName.equals(cleanTarget, ignoreCase = true) || displayName.equals(contactName.lowercase().trim(), ignoreCase = true)) {
                            return number // Exact match!
                        } else if (displayName.contains(cleanTarget) || (cleanTarget.isNotEmpty() && cleanTarget.contains(displayName))) {
                            bestMatch = number // Partial match!
                        }
                        for (token in searchTokens) {
                            if (token.length >= 3 && displayName.contains(token)) {
                                if (bestMatch == null) bestMatch = number
                            }
                        }
                    }
                }
                if (bestMatch != null) return bestMatch
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
        return null
    }

    private fun formatPhoneForWhatsApp(raw: String): String {
        var digits = raw.replace(Regex("[^0-9]"), "")
        if (digits.length == 10) {
            digits = "91$digits"
        }
        return digits
    }

    private fun isAccessibilityServiceEnabled(): Boolean {
        try {
            val expectedComponentName = ComponentName(this, NexusAccessibilityService::class.java)
            val enabledServicesSetting = Settings.Secure.getString(
                contentResolver,
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
            ) ?: return false

            val colonSplitter = TextUtils.SimpleStringSplitter(':')
            colonSplitter.setString(enabledServicesSetting)

            while (colonSplitter.hasNext()) {
                val componentNameString = colonSplitter.next()
                val enabledService = ComponentName.unflattenFromString(componentNameString)
                if (enabledService != null && enabledService == expectedComponentName) {
                    return true
                }
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
        return false
    }

    private fun executeAndroidAction(type: String, target: String, parameters: Map<String, Any> = emptyMap()): Boolean {
        return try {
            val lowerTarget = target.lowercase()
            val audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager

            when (type.uppercase()) {
                "PAUSE_SPOTIFY", "STOP_SPOTIFY", "PAUSE_MUSIC" -> {
                    // 1. Broadcast ACTION_MEDIA_BUTTON KEYCODE_MEDIA_PAUSE to com.spotify.music
                    val spotifyDown = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                        setPackage("com.spotify.music")
                        putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    }
                    sendOrderedBroadcast(spotifyDown, null)

                    val spotifyUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                        setPackage("com.spotify.music")
                        putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    }
                    sendOrderedBroadcast(spotifyUp, null)

                    // 2. Broadcast KEYCODE_MEDIA_PLAY_PAUSE toggle to com.spotify.music
                    val spotifyToggleDown = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                        setPackage("com.spotify.music")
                        putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                    }
                    sendOrderedBroadcast(spotifyToggleDown, null)

                    val spotifyToggleUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                        setPackage("com.spotify.music")
                        putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                    }
                    sendOrderedBroadcast(spotifyToggleUp, null)

                    // 3. Global ACTION_MEDIA_BUTTON broadcast to system receivers
                    val globalDown = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                        putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    }
                    sendOrderedBroadcast(globalDown, null)

                    val globalUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                        putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    }
                    sendOrderedBroadcast(globalUp, null)

                    // 4. Dispatch media key via AudioManager
                    audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    true
                }
                "PLAY_SPOTIFY", "RESUME_SPOTIFY" -> {
                    val query = parameters["query"] as? String ?: ""
                    if (query.isNotBlank()) {
                        val intent = Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH).apply {
                            putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
                            putExtra(SearchManager.QUERY, query)
                            setPackage("com.spotify.music")
                            flags = Intent.FLAG_ACTIVITY_NEW_TASK
                        }
                        try {
                            startActivity(intent)
                            true
                        } catch (e: Exception) {
                            val pm = packageManager
                            val launchIntent = pm.getLaunchIntentForPackage("com.spotify.music")
                                ?: Intent(Intent.ACTION_VIEW, Uri.parse("https://open.spotify.com/search/${Uri.encode(query)}"))
                            launchIntent.flags = Intent.FLAG_ACTIVITY_NEW_TASK
                            startActivity(launchIntent)
                            true
                        }
                    } else {
                        // 1. Broadcast KEYCODE_MEDIA_PLAY to com.spotify.music
                        val spotifyDown = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                            setPackage("com.spotify.music")
                            putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY))
                        }
                        sendOrderedBroadcast(spotifyDown, null)

                        val spotifyUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                            setPackage("com.spotify.music")
                            putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY))
                        }
                        sendOrderedBroadcast(spotifyUp, null)

                        // 2. Broadcast KEYCODE_MEDIA_PLAY_PAUSE to com.spotify.music
                        val spotifyToggleDown = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                            setPackage("com.spotify.music")
                            putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                        }
                        sendOrderedBroadcast(spotifyToggleDown, null)

                        val spotifyToggleUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                            setPackage("com.spotify.music")
                            putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                        }
                        sendOrderedBroadcast(spotifyToggleUp, null)

                        // 3. Global ACTION_MEDIA_BUTTON broadcasts
                        val globalDown = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                            putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY))
                        }
                        sendOrderedBroadcast(globalDown, null)

                        val globalUp = Intent(Intent.ACTION_MEDIA_BUTTON).apply {
                            putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY))
                        }
                        sendOrderedBroadcast(globalUp, null)

                        // 4. Dispatch media key via AudioManager
                        audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY))
                        audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY))
                        audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                        audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))

                        // 5. If Spotify is in background, bring Spotify to top to ensure playback resumes
                        try {
                            val pm = packageManager
                            val launchIntent = pm.getLaunchIntentForPackage("com.spotify.music")
                            if (launchIntent != null) {
                                launchIntent.flags = Intent.FLAG_ACTIVITY_NEW_TASK
                                startActivity(launchIntent)
                            }
                        } catch (_: Exception) {}

                        true
                    }
                }
                "TOGGLE_SPOTIFY" -> {
                    val down = KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE)
                    val up = KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE)
                    audioManager.dispatchMediaKeyEvent(down)
                    audioManager.dispatchMediaKeyEvent(up)
                    true
                }
                "OPEN_APP", "LAUNCH_APP" -> {
                    when {
                        lowerTarget.contains("spotify") -> {
                            val pm = packageManager
                            val intent = pm.getLaunchIntentForPackage("com.spotify.music")
                                ?: Intent(Intent.ACTION_VIEW, Uri.parse("https://open.spotify.com"))
                            intent.flags = Intent.FLAG_ACTIVITY_NEW_TASK
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("camera") -> {
                            val intent = Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA)
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("gallery") || lowerTarget.contains("photo") || lowerTarget.contains("image") -> {
                            val intent = Intent(Intent.ACTION_VIEW).apply {
                                setType("image/*")
                            }
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("youtube") -> {
                            val pm = packageManager
                            val intent = pm.getLaunchIntentForPackage("com.google.android.youtube")
                                ?: Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com"))
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("whatsapp") -> {
                            val pm = packageManager
                            val intent = pm.getLaunchIntentForPackage("com.whatsapp")
                                ?: Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me"))
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("instagram") || lowerTarget.contains("insta") -> {
                            val pm = packageManager
                            val intent = pm.getLaunchIntentForPackage("com.instagram.android")
                                ?: Intent(Intent.ACTION_VIEW, Uri.parse("https://www.instagram.com"))
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("settings") -> {
                            val intent = Intent(Settings.ACTION_SETTINGS)
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("calculator") -> {
                            val intent = Intent(Intent.ACTION_MAIN).apply {
                                addCategory(Intent.CATEGORY_APP_CALCULATOR)
                            }
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("browser") || lowerTarget.startsWith("http") -> {
                            val url = if (lowerTarget.startsWith("http")) target else "https://www.google.com"
                            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("dial") || lowerTarget.contains("phone") || lowerTarget.contains("call") -> {
                            val intent = Intent(Intent.ACTION_DIAL)
                            startActivity(intent)
                            true
                        }
                        lowerTarget.contains("map") -> {
                            val intent = Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=maps"))
                            startActivity(intent)
                            true
                        }
                        else -> {
                            val pm = packageManager
                            val intent = pm.getLaunchIntentForPackage(target)
                            if (intent != null) {
                                startActivity(intent)
                                true
                            } else {
                                false
                            }
                        }
                    }
                }
                "SEND_WHATSAPP_MESSAGE", "WHATSAPP_MESSAGE" -> {
                    NexusAccessibilityService.requestAutoSend()
                    if (!isAccessibilityServiceEnabled()) {
                        try {
                            val accIntent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).apply {
                                flags = Intent.FLAG_ACTIVITY_NEW_TASK
                            }
                            startActivity(accIntent)
                        } catch (_: Exception) {}
                    }
                    var message = parameters["message"] as? String ?: target
                    val contact = parameters["contact"] as? String ?: ""

                    if (message.isBlank() || message == target) {
                        message = target
                    }

                    var phoneNumber = contact.replace(Regex("[^0-9]"), "")

                    if (phoneNumber.length < 7 && contact.isNotBlank()) {
                        val foundNum = findPhoneNumberForContact(contact)
                        if (foundNum != null) {
                            phoneNumber = foundNum.replace(Regex("[^0-9]"), "")
                        }
                    }

                    if (phoneNumber.length >= 7) {
                        val formattedPhone = formatPhoneForWhatsApp(phoneNumber)
                        val url = "https://api.whatsapp.com/send?phone=$formattedPhone&text=${Uri.encode(message)}"
                        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                            setPackage("com.whatsapp")
                            flags = Intent.FLAG_ACTIVITY_NEW_TASK
                        }
                        try {
                            startActivity(intent)
                            true
                        } catch (e: Exception) {
                            val w4bIntent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                                setPackage("com.whatsapp.w4b")
                                flags = Intent.FLAG_ACTIVITY_NEW_TASK
                            }
                            startActivity(w4bIntent)
                            true
                        }
                    } else {
                        try {
                            val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            val clip = ClipData.newPlainText("NEXUS WhatsApp Message", message)
                            clipboard.setPrimaryClip(clip)
                        } catch (e: Exception) {}

                        val sendIntent = Intent(Intent.ACTION_SEND).apply {
                            putExtra(Intent.EXTRA_TEXT, message)
                            this.type = "text/plain"
                            setPackage("com.whatsapp")
                            flags = Intent.FLAG_ACTIVITY_NEW_TASK
                        }
                        try {
                            startActivity(sendIntent)
                            true
                        } catch (e: Exception) {
                            val pm = packageManager
                            val launchIntent = pm.getLaunchIntentForPackage("com.whatsapp")
                            if (launchIntent != null) {
                                launchIntent.flags = Intent.FLAG_ACTIVITY_NEW_TASK
                                startActivity(launchIntent)
                                true
                            } else false
                        }
                    }
                }
                "OPEN_URL", "BROWSE" -> {
                    val url = if (target.startsWith("http")) target else "https://$target"
                    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                    startActivity(intent)
                    true
                }
                "OPEN_ACCESSIBILITY_SETTINGS" -> {
                    val intent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).apply {
                        flags = Intent.FLAG_ACTIVITY_NEW_TASK
                    }
                    startActivity(intent)
                    true
                }
                else -> false
            }
        } catch (e: Exception) {
            e.printStackTrace()
            false
        }
    }
}
