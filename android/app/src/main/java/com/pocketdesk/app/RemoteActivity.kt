package com.pocketdesk.app

import android.annotation.SuppressLint
import android.app.DownloadManager
import android.content.Intent
import android.content.pm.ActivityInfo
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.google.android.material.appbar.MaterialToolbar
import com.google.android.material.button.MaterialButton

class RemoteActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_URL = "extra_url"
        const val EXTRA_LABEL = "extra_label"
        private const val MAX_AUTO_RETRIES = 6
        private const val RETRY_DELAY_MS = 2500L
    }

    private lateinit var webView: WebView
    private lateinit var progressBar: ProgressBar
    private lateinit var toolbar: MaterialToolbar
    private lateinit var retryOverlay: LinearLayout
    private lateinit var retryStatus: TextView
    private lateinit var retrySpinner: ProgressBar

    private var targetUrl: String = ""
    private var allowedHost: String = ""
    private var fileUploadCallback: ValueCallback<Array<Uri>>? = null
    private var isFullscreen = false
    private var customFullscreenView: View? = null
    private var customViewCallback: WebChromeClient.CustomViewCallback? = null

    private val mainHandler = Handler(Looper.getMainLooper())
    private var retryCount = 0
    private var hadMainFrameError = false
    private val retryRunnable = Runnable {
        if (!isFinishing && !isDestroyed && targetUrl.isNotBlank()) {
            hadMainFrameError = false
            webView.loadUrl(targetUrl)
        }
    }

    private val fileChooserLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = fileUploadCallback
        fileUploadCallback = null
        if (callback == null) return@registerForActivityResult

        val data = result.data
        if (result.resultCode != RESULT_OK || data == null) {
            callback.onReceiveValue(null)
            return@registerForActivityResult
        }

        val uris = mutableListOf<Uri>()
        val clipData = data.clipData
        if (clipData != null) {
            for (i in 0 until clipData.itemCount) {
                uris.add(clipData.getItemAt(i).uri)
            }
        } else if (data.data != null) {
            uris.add(data.data!!)
        }
        callback.onReceiveValue(if (uris.isEmpty()) null else uris.toTypedArray())
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_remote)

        targetUrl = intent.getStringExtra(EXTRA_URL).orEmpty()
        val label = intent.getStringExtra(EXTRA_LABEL) ?: getString(R.string.app_name)
        allowedHost = Uri.parse(targetUrl).host.orEmpty().lowercase()

        toolbar = findViewById(R.id.remote_toolbar)
        progressBar = findViewById(R.id.remote_progress)
        webView = findViewById(R.id.remote_webview)
        retryOverlay = findViewById(R.id.retry_overlay)
        retryStatus = findViewById(R.id.retry_status)
        retrySpinner = findViewById(R.id.retry_spinner)

        findViewById<MaterialButton>(R.id.btn_retry_now).setOnClickListener {
            mainHandler.removeCallbacks(retryRunnable)
            retryCount = 0
            hadMainFrameError = false
            retrySpinner.visibility = View.VISIBLE
            retryStatus.text = "Connecting to tunnel..."
            if (targetUrl.isNotBlank()) {
                webView.loadUrl(targetUrl)
            }
        }

        toolbar.title = label
        toolbar.setNavigationOnClickListener { finish() }
        toolbar.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                R.id.action_reload -> {
                    mainHandler.removeCallbacks(retryRunnable)
                    retryCount = 0
                    hadMainFrameError = false
                    webView.reload()
                    true
                }
                R.id.action_fullscreen -> {
                    toggleFullscreen()
                    true
                }
                else -> false
            }
        }

        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)

        with(webView.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = true
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setSupportMultipleWindows(false)
            useWideViewPort = true
            loadWithOverviewMode = true
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val reqUri = request?.url ?: return true
                val isSameHost = reqUri.scheme.equals("https", ignoreCase = true) &&
                    reqUri.host.orEmpty().lowercase() == allowedHost
                if (isSameHost) {
                    return false
                }
                Toast.makeText(this@RemoteActivity, "Blocked external navigation.", Toast.LENGTH_SHORT).show()
                return true
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                if (request?.isForMainFrame != true) return
                hadMainFrameError = true
                webView.visibility = View.INVISIBLE
                retryOverlay.visibility = View.VISIBLE

                if (retryCount < MAX_AUTO_RETRIES) {
                    retryCount += 1
                    retrySpinner.visibility = View.VISIBLE
                    retryStatus.text = "Waiting for tunnel DNS/VPN route (attempt $retryCount/$MAX_AUTO_RETRIES)..."
                    mainHandler.removeCallbacks(retryRunnable)
                    mainHandler.postDelayed(retryRunnable, RETRY_DELAY_MS)
                } else {
                    retrySpinner.visibility = View.GONE
                    val desc = error?.description?.toString().orEmpty()
                    retryStatus.text = "Could not reach tunnel ($desc). Verify PocketDesk is running on PC, then tap Retry Now."
                }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                if (!hadMainFrameError) {
                    retryCount = 0
                    retryOverlay.visibility = View.GONE
                    webView.visibility = View.VISIBLE
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                if (newProgress in 1..99) {
                    progressBar.visibility = View.VISIBLE
                    progressBar.progress = newProgress
                } else {
                    progressBar.visibility = View.GONE
                }
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                fileUploadCallback?.onReceiveValue(null)
                fileUploadCallback = filePathCallback
                val pickerIntent = Intent(Intent.ACTION_GET_CONTENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                fileChooserLauncher.launch(Intent.createChooser(pickerIntent, "Select files to upload"))
                return true
            }

            override fun onShowCustomView(view: View?, callback: CustomViewCallback?) {
                if (view == null) return
                if (customFullscreenView != null) {
                    callback?.onCustomViewHidden()
                    return
                }
                customFullscreenView = view
                customViewCallback = callback
                val decor = window.decorView as FrameLayout
                decor.addView(
                    view,
                    FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT
                    )
                )
                setFullscreenState(true)
            }

            override fun onHideCustomView() {
                val view = customFullscreenView ?: return
                val decor = window.decorView as FrameLayout
                decor.removeView(view)
                customFullscreenView = null
                customViewCallback?.onCustomViewHidden()
                customViewCallback = null
                setFullscreenState(false)
            }
        }

        webView.setDownloadListener { url, userAgent, contentDisposition, mimetype, _ ->
            val reqUri = Uri.parse(url)
            if (!reqUri.scheme.equals("https", ignoreCase = true) || reqUri.host.orEmpty().lowercase() != allowedHost) {
                Toast.makeText(this, "Blocked download from untrusted host.", Toast.LENGTH_SHORT).show()
                return@setDownloadListener
            }
            val fileName = URLUtil.guessFileName(url, contentDisposition, mimetype)
            val request = DownloadManager.Request(reqUri).apply {
                setMimeType(mimetype)
                addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url).orEmpty())
                addRequestHeader("User-Agent", userAgent)
                setTitle(fileName)
                setDescription("Downloading from PocketDesk PC")
                setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fileName)
            }
            val dm = getSystemService(DOWNLOAD_SERVICE) as DownloadManager
            dm.enqueue(request)
            Toast.makeText(this, "Downloading $fileName to Downloads", Toast.LENGTH_SHORT).show()
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (customFullscreenView != null) {
                    webView.webChromeClient?.onHideCustomView()
                } else if (isFullscreen) {
                    setFullscreenState(false)
                } else if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    finish()
                }
            }
        })

        if (targetUrl.isNotBlank()) {
            webView.loadUrl(targetUrl)
        }
    }

    private fun toggleFullscreen() {
        setFullscreenState(!isFullscreen)
    }

    private fun setFullscreenState(active: Boolean) {
        isFullscreen = active
        requestedOrientation = if (isFullscreen) {
            ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        } else {
            ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
        val controller = WindowCompat.getInsetsController(window, window.decorView)
        if (isFullscreen) {
            toolbar.visibility = View.GONE
            controller.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            controller.hide(WindowInsetsCompat.Type.systemBars())
        } else {
            toolbar.visibility = View.VISIBLE
            controller.show(WindowInsetsCompat.Type.systemBars())
        }
    }

    override fun onDestroy() {
        mainHandler.removeCallbacks(retryRunnable)
        fileUploadCallback?.onReceiveValue(null)
        fileUploadCallback = null
        webView.destroy()
        super.onDestroy()
    }
}
