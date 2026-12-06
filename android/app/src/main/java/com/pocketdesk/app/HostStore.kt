package com.pocketdesk.app

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject

data class SavedHost(val label: String, val url: String)

object HostStore {
    private const val PREFS = "pocketdesk_hosts"
    private const val KEY_LIST = "hosts_json"

    fun normalizeHttpsUrl(raw: String): String? {
        val trimmed = raw.trim().trimEnd('/')
        if (trimmed.isEmpty()) return null
        val uri = Uri.parse(trimmed)
        if (!uri.scheme.equals("https", ignoreCase = true)) return null
        if (uri.host.isNullOrBlank()) return null
        return uri.toString().trimEnd('/')
    }

    fun loadHosts(context: Context): List<SavedHost> {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val raw = prefs.getString(KEY_LIST, "[]") ?: "[]"
        val list = mutableListOf<SavedHost>()
        runCatching {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val obj = arr.getJSONObject(i)
                val label = obj.optString("label", "My PC")
                val url = obj.optString("url", "")
                if (url.isNotBlank()) list.add(SavedHost(label, url))
            }
        }
        return list
    }

    fun saveHost(context: Context, host: SavedHost) {
        val existing = loadHosts(context).filterNot { it.url == host.url }.toMutableList()
        existing.add(0, host)
        persist(context, existing.take(10))
    }

    fun deleteHost(context: Context, url: String) {
        val filtered = loadHosts(context).filterNot { it.url == url }
        persist(context, filtered)
    }

    private fun persist(context: Context, hosts: List<SavedHost>) {
        val arr = JSONArray()
        hosts.forEach { h ->
            arr.put(JSONObject().put("label", h.label).put("url", h.url))
        }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_LIST, arr.toString())
            .apply()
    }
}
