package com.pocketdesk.app

import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.button.MaterialButton
import com.google.android.material.textfield.TextInputEditText

class MainActivity : AppCompatActivity() {

    private lateinit var inputLabel: TextInputEditText
    private lateinit var inputUrl: TextInputEditText
    private lateinit var hostsContainer: LinearLayout
    private lateinit var emptyHostsText: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        inputLabel = findViewById(R.id.input_label)
        inputUrl = findViewById(R.id.input_url)
        hostsContainer = findViewById(R.id.hosts_container)
        emptyHostsText = findViewById(R.id.empty_hosts_text)

        findViewById<MaterialButton>(R.id.btn_connect).setOnClickListener {
            val rawUrl = inputUrl.text?.toString().orEmpty()
            val normalized = HostStore.normalizeHttpsUrl(rawUrl)
            if (normalized == null) {
                Toast.makeText(this, getString(R.string.invalid_url), Toast.LENGTH_LONG).show()
                return@setOnClickListener
            }
            val label = inputLabel.text?.toString()?.trim().takeUnless { it.isNullOrEmpty() } ?: "Windows PC"
            val host = SavedHost(label, normalized)
            HostStore.saveHost(this, host)
            renderSavedHosts()
            openRemote(host)
        }

        renderSavedHosts()
    }

    override fun onResume() {
        super.onResume()
        renderSavedHosts()
    }

    private fun renderSavedHosts() {
        val hosts = HostStore.loadHosts(this)
        hostsContainer.removeAllViews()
        emptyHostsText.visibility = if (hosts.isEmpty()) View.VISIBLE else View.GONE

        val inflater = LayoutInflater.from(this)
        hosts.forEach { host ->
            val card = inflater.inflate(R.layout.item_host, hostsContainer, false)
            card.findViewById<TextView>(R.id.host_label_text).text = host.label
            card.findViewById<TextView>(R.id.host_url_text).text = host.url
            card.findViewById<View>(R.id.host_open_area).setOnClickListener { openRemote(host) }
            card.findViewById<ImageButton>(R.id.host_delete_btn).setOnClickListener {
                HostStore.deleteHost(this, host.url)
                renderSavedHosts()
            }
            hostsContainer.addView(card)
        }
    }

    private fun openRemote(host: SavedHost) {
        val intent = Intent(this, RemoteActivity::class.java).apply {
            putExtra(RemoteActivity.EXTRA_URL, host.url)
            putExtra(RemoteActivity.EXTRA_LABEL, host.label)
        }
        startActivity(intent)
    }
}
