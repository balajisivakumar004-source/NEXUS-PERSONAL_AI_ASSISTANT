package com.ultron.companion

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat

class MainActivity : AppCompatActivity() {

    private val PERMISSION_REQUEST_CODE = 101

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        
        val layout = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            setPadding(50, 100, 50, 50)
            gravity = android.view.Gravity.CENTER_HORIZONTAL
        }

        val titleTv = android.widget.TextView(this).apply {
            text = "NEXUS"
            textSize = 24f
            setTypeface(null, android.graphics.Typeface.BOLD)
            setPadding(0, 0, 0, 80)
        }
        layout.addView(titleTv)

        val ipInput = EditText(this).apply {
            hint = "Enter PC NEXUS IP (e.g. 192.168.1.50)"
            setText(getSharedPreferences("ultron_prefs", Context.MODE_PRIVATE).getString("server_ip", "127.0.0.1"))
            setPadding(30, 30, 30, 30)
        }
        layout.addView(ipInput)

        val connectBtn = Button(this).apply {
            text = "Save & Connect"
            setPadding(40, 40, 40, 40)
        }
        connectBtn.setOnClickListener {
            val ip = ipInput.text.toString().trim()
            if (ip.isNotEmpty()) {
                getSharedPreferences("ultron_prefs", Context.MODE_PRIVATE).edit().putString("server_ip", ip).apply()
                Toast.makeText(this, "IP Saved: $ip. Starting Service.", Toast.LENGTH_SHORT).show()
                startCompanionService()
            } else {
                Toast.makeText(this, "Please enter a valid IP address.", Toast.LENGTH_SHORT).show()
            }
        }
        layout.addView(connectBtn)

        val openChatBtn = Button(this).apply {
            text = "💬 Open NEXUS AI Chat"
            setPadding(40, 40, 40, 40)
        }
        openChatBtn.setOnClickListener {
            startActivity(Intent(this, ChatActivity::class.java))
        }
        layout.addView(openChatBtn)

        setContentView(layout)

        checkAndRequestPermissions()
    }

    private fun checkAndRequestPermissions() {
        val permissionsNeeded = mutableListOf<String>()
        val permissions = arrayOf(
            Manifest.permission.CALL_PHONE,
            Manifest.permission.READ_CONTACTS,
            Manifest.permission.CAMERA,
            Manifest.permission.RECORD_AUDIO
        )
        
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU) {
            permissionsNeeded.add(Manifest.permission.READ_MEDIA_AUDIO)
            permissionsNeeded.add(Manifest.permission.READ_MEDIA_VIDEO)
            permissionsNeeded.add(Manifest.permission.READ_MEDIA_IMAGES)
        }

        for (p in permissions) {
            if (ContextCompat.checkSelfPermission(this, p) != PackageManager.PERMISSION_GRANTED) {
                permissionsNeeded.add(p)
            }
        }

        if (permissionsNeeded.isNotEmpty()) {
            ActivityCompat.requestPermissions(this, permissionsNeeded.toTypedArray(), PERMISSION_REQUEST_CODE)
        } else {
            checkOverlayPermissionAndStart()
        }
    }

    private fun checkOverlayPermissionAndStart() {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
            if (!android.provider.Settings.canDrawOverlays(this)) {
                Toast.makeText(this, "Please enable 'Display over other apps' to allow background command execution.", Toast.LENGTH_LONG).show()
                val intent = Intent(
                    android.provider.Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    android.net.Uri.parse("package:$packageName")
                )
                startActivityForResult(intent, 1234)
            } else {
                checkBatteryOptimizationAndStart()
            }
        } else {
            startCompanionService()
        }
    }

    private fun checkBatteryOptimizationAndStart() {
        startCompanionService()
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
            val pm = getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
            if (!pm.isIgnoringBatteryOptimizations(packageName)) {
                Toast.makeText(this, "Please whitelist NEXUS from Battery Optimizations to keep service alive.", Toast.LENGTH_LONG).show()
                val intent = Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = android.net.Uri.parse("package:$packageName")
                }
                startActivityForResult(intent, 5678)
            }
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 1234) {
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
                if (android.provider.Settings.canDrawOverlays(this)) {
                    Toast.makeText(this, "Overlay permission granted.", Toast.LENGTH_SHORT).show()
                    checkBatteryOptimizationAndStart()
                } else {
                    Toast.makeText(this, "Warning: Overlay permission not granted. Background commands may fail.", Toast.LENGTH_LONG).show()
                    checkBatteryOptimizationAndStart()
                }
            }
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == PERMISSION_REQUEST_CODE) {
            Toast.makeText(this, "Permissions updated. Checking overlay permission.", Toast.LENGTH_SHORT).show()
            checkOverlayPermissionAndStart()
        }
    }

    private fun startCompanionService() {
        val serviceIntent = Intent(this, UltronCompanionAgent::class.java)
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            startForegroundService(serviceIntent)
        } else {
            startService(serviceIntent)
        }
    }
}
