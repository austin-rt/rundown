package app.rundown.tv;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** Shows the wall calendar full screen and keeps retrying until the server answers. */
public class MainActivity extends Activity {
    private static final long RETRY_MS = 5000;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView web;
    private String boardUrl;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        boardUrl = getString(R.string.board_url);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        startForegroundService(new Intent(this, BoardService.class));
        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) retry();
            }
        });
        setContentView(web);
        hideSystemUi();
        web.loadUrl(pageUrl(getIntent()));
    }

    // `am start -d <board url>#key=…` hands the page its write key once; the page keeps it and drops it from the address.
    private String pageUrl(Intent intent) {
        Uri data = intent.getData();
        return data != null && "https".equals(data.getScheme()) && Uri.parse(boardUrl).getHost().equals(data.getHost())
            ? data.toString() : boardUrl;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent.getData() != null) web.loadUrl(pageUrl(intent));
    }

    private void retry() {
        handler.removeCallbacksAndMessages(null);
        handler.postDelayed(new Runnable() {
            @Override
            public void run() {
                web.loadUrl(boardUrl);
            }
        }, RETRY_MS);
    }

    private void hideSystemUi() {
        web.setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
    }

    @Override
    protected void onResume() {
        super.onResume();
        hideSystemUi();
        web.requestFocus();
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        // Back would close the calendar, so the page gets it instead: it closes the menu or returns to now.
        if (event.getKeyCode() == KeyEvent.KEYCODE_BACK) {
            if (event.getAction() == KeyEvent.ACTION_UP) web.evaluateJavascript("dispatchEvent(new Event('remoteback'))", null);
            return true;
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        web.destroy();
        super.onDestroy();
    }
}
