package dev.aurora.aurora_phone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder

/**
 * Keeps the app's process running while it is in the background, so its connection to Aurora (the ADP channel,
 * in Dart) stays up and announcements arrive. Android 14+ freezes a background app within seconds and its
 * socket dies with it (2026-11-19: an announcement went to the web push instead). A foreground service shows a
 * quiet "Aurora connected" notification while it runs; the user switches it off in the app's settings.
 */
class KeepAliveService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "Aurora connection", NotificationManager.IMPORTANCE_MIN).apply {
                    description = "Stays connected to Aurora while the app is in the background"
                    setShowBadge(false)
                })
        }
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) Notification.Builder(this, CHANNEL)
                      else @Suppress("DEPRECATION") Notification.Builder(this)
        val note = builder
            .setContentTitle("Aurora")
            .setContentText("Connected, announcements arrive")
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
        // "location" (the permission is granted): Aurora may ask for the location while the app is in the background
        val location = intent?.getBooleanExtra("location", false) == true
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            var type = ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
            if (location) type = type or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
            startForeground(ID, note, type)
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && location) {
            startForeground(ID, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        } else {
            startForeground(ID, note)
        }
        return START_STICKY
    }

    companion object {
        const val CHANNEL = "aurora_link"
        const val ID = 4201
    }
}
