package dev.aurora.aurora_phone

import android.appwidget.AppWidgetManager
import android.content.Context
import android.content.SharedPreferences
import android.graphics.Color
import android.net.Uri
import android.view.View
import android.widget.RemoteViews
import es.antonborri.home_widget.HomeWidgetBackgroundIntent
import es.antonborri.home_widget.HomeWidgetLaunchIntent
import es.antonborri.home_widget.HomeWidgetProvider

/**
 * Aurora on the home screen. The app (lib/widget.dart) writes what to show: the phase, a status line (what waits for
 * the user, what runs), the last words; this draws it. TALK opens the app listening (aurora://talk), HUSH hushes
 * Aurora without opening it (aurora://hush, handled by the running app), a tap elsewhere opens the app.
 */
class AuroraWidget : HomeWidgetProvider() {
    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray,
                          widgetData: SharedPreferences) {
        for (id in appWidgetIds) {
            val v = RemoteViews(context.packageName, R.layout.aurora_widget).apply {
                setTextViewText(R.id.phase, widgetData.getString("phase", "IDLE"))
                setTextColor(R.id.phase, color(widgetData.getString("phase_color", null), "#9A88B8"))
                setTextViewText(R.id.status, widgetData.getString("status", "READY"))
                setTextColor(R.id.status, color(widgetData.getString("status_color", null), "#9A88B8"))
                setTextViewText(R.id.text, widgetData.getString("text", "Connecting to Aurora…"))
                setTextColor(R.id.dot, color(widgetData.getString("dot_color", null), "#FF6B8A"))
                setOnClickPendingIntent(R.id.root,
                    HomeWidgetLaunchIntent.getActivity(context, MainActivity::class.java, Uri.parse("aurora://open")))
                setOnClickPendingIntent(R.id.talk,
                    HomeWidgetLaunchIntent.getActivity(context, MainActivity::class.java, Uri.parse("aurora://talk")))
                setOnClickPendingIntent(R.id.hush,
                    HomeWidgetBackgroundIntent.getBroadcast(context, Uri.parse("aurora://hush")))
                // Aurora waits for "yes": its question and Yes / No instead of Talk / Hush
                val confirm = widgetData.getString("confirm", "") ?: ""
                if (confirm.isNotEmpty()) {
                    setTextViewText(R.id.text, confirm)
                    setViewVisibility(R.id.yesno, View.VISIBLE)
                    setViewVisibility(R.id.buttons, View.GONE)
                } else {
                    setViewVisibility(R.id.yesno, View.GONE)
                    setViewVisibility(R.id.buttons, View.VISIBLE)
                }
                setOnClickPendingIntent(R.id.yes,
                    HomeWidgetBackgroundIntent.getBroadcast(context, Uri.parse("aurora://yes")))
                setOnClickPendingIntent(R.id.no,
                    HomeWidgetBackgroundIntent.getBroadcast(context, Uri.parse("aurora://no")))
            }
            appWidgetManager.updateAppWidget(id, v)
        }
    }

    private fun color(s: String?, fallback: String): Int =
        try { Color.parseColor(s ?: fallback) } catch (e: IllegalArgumentException) { Color.parseColor(fallback) }
}
