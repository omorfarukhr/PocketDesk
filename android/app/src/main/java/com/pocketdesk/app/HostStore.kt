package com.pocketdesk.app

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject

data class SavedHost(val label: String, val url: String)
data class ParsedQr(val baseUrl: String, val pairCode: String?)

object HostStore {
    private const val PREFS = "pocketdesk_hosts"
    private const val KEY_LIST = "hosts_json"
    private val PAIR_CODE_REGEX = Regex("pair=(\\d{6})")

    fun normalizeHttpsUrl(raw: String): String? {
        val trimmed = raw.trim().trimEnd('/')
        if (trimmed.isEmpty()) return null
        val uri = Uri.parse(trimmed)
        if (!uri.scheme.equals("https", ignoreCase = true)) return null
        val host = uri.host
        if (host.isNullOrBlank()) return null
        val portSuffix = if (uri.port != -1) ":${uri.port}" else ""
        return "https://$host$portSuffix"
    }

    fun parseQrPayload(raw: String): ParsedQr? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        val uri = Uri.parse(trimmed)
        if (!uri.scheme.equals("https", ignoreCase = true)) return null
        val host = uri.host
        if (host.isNullOrBlank()) return null
        val portSuffix = if (uri.port != -1) ":${uri.port}" else ""
        val baseUrl = "https://$host$portSuffix"
        val fragment = uri.fragment.orEmpty()
        val pairCode = PAIR_CODE_REGEX.find(fragment)?.groupValues?.getOrNull(1)
        return ParsedQr(baseUrl = baseUrl, pairCode = pairCode)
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
