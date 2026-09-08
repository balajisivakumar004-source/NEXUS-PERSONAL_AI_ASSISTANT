package com.ultron.companion.ultron_companion

import android.accessibilityservice.AccessibilityService
import android.view.accessibility.AccessibilityEvent

class NexusAccessibilityService : AccessibilityService() {

    companion object {
        @JvmStatic
        @Volatile
        var autoSendRequested: Boolean = false

        @JvmStatic
        @Volatile
        var autoSendRequestedTime: Long = 0L

        fun requestAutoSend() {
            // Auto-send disabled per user request
        }
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Auto-touching send button completely removed per user directive.
    }

    override fun onInterrupt() {
    }
}
