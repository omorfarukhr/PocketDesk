package com.pocketdesk.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.textfield.TextInputEditText
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

class MainActivity : AppCompatActivity() {

    private lateinit var inputLabel: TextInputEditText
    private lateinit var inputUrl: TextInputEditText
    private lateinit var hostsContainer: LinearLayout
    private lateinit var emptyHostsText: TextView

    private val qrLauncher = registerForActivityResult(ScanContract()) { result ->
        val contents = result.contents ?: return@registerForActivityResult
        val parsed = HostStore.parseQrPayload(contents)
        if (parsed == null) {
            Toast.makeText(this, getString(R.string.invalid_url), Toast.LENGTH_LONG).show()
            return@registerForActivityResult
        }
        val label = inputLabel.text?.toString()?.trim().takeUnless { it.isNullOrEmpty() } ?: "Windows PC"
        val host = SavedHost(label, parsed.baseUrl)
        HostStore.saveHost(this, host)
        inputUrl.setText(parsed.baseUrl)
        renderSavedHosts()

        val launchUrl = if (parsed.pairCode != null) {
            "${parsed.baseUrl}/#pair=${parsed.pairCode}"
        } else {
            parsed.baseUrl
        }
        openRemote(label, launchUrl)
    }

    private val cameraPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            launchQrScanner()
        } else {
            Toast.makeText(this, getString(R.string.camera_denied), Toast.LENGTH_LONG).show()
        }
    }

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
            openRemote(host.label, host.url)
        }

        findViewById<MaterialButton>(R.id.btn_scan_qr).setOnClickListener {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                launchQrScanner()
            } else {
                cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
            }
        }

        renderSavedHosts()
    }

    override fun onResume() {
        super.onResume()
        renderSavedHosts()
    }

    private fun launchQrScanner() {
        val options = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt(getString(R.string.qr_prompt))
            setBeepEnabled(false)
            setOrientationLocked(true)
        }
        qrLauncher.launch(options)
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
            card.findViewById<View>(R.id.host_open_area).setOnClickListener { openRemote(host.label, host.url) }
            card.findViewById<ImageButton>(R.id.host_delete_btn).setOnClickListener {
                HostStore.deleteHost(this, host.url)
                renderSavedHosts()
            }
            hostsContainer.addView(card)
        }
    }

    private fun openRemote(label: String, url: String) {
        val intent = Intent(this, RemoteActivity::class.java).apply {
            putExtra(RemoteActivity.EXTRA_URL, url)
            putExtra(RemoteActivity.EXTRA_LABEL, label)
        }
        startActivity(intent)
    }
}
