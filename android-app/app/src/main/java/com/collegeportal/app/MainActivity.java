package com.collegeportal.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;

/** Shows the college portal website as an app, with file upload, downloads and the back button. */
public class MainActivity extends Activity {
    private static final int PICK_FILE = 1;
    private static final String SAVED = "portal";

    private WebView web;
    private View offline;
    private TextView message;
    private EditText address;
    private boolean failed;
    private ValueCallback<Uri[]> waitingForFile;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        offline = offlineScreen();
        offline.setVisibility(View.GONE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.brand));
        root.addView(web);
        root.addView(offline);
        keepClearOfSystemBars(root);
        setContentView(root);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Dialogs());
        web.setDownloadListener((url, agent, disposition, type, length) -> download(url, disposition, type));

        if (state == null || web.restoreState(state) == null) {
            String start = portal();
            if (start == null) {
                showOffline(R.string.first_time);
            } else {
                web.loadUrl(start);
            }
        }
    }

    /** The portal's address: the one typed on this phone, or on the emulator its link to this computer. */
    private String portal() {
        String saved = getSharedPreferences(SAVED, MODE_PRIVATE).getString("url", null);
        if (saved != null) {
            return saved;
        }
        return onEmulator() ? getString(R.string.portal_url) : null;
    }

    private static boolean onEmulator() {
        return "ranchu".equals(Build.HARDWARE) || "goldfish".equals(Build.HARDWARE)
                || Build.FINGERPRINT.startsWith("generic");
    }

    /** Turns "192.168.1.5" or "http://192.168.1.5:5000/login" into "http://192.168.1.5:5000"; null if unusable. */
    static String cleanAddress(String typed) {
        String text = typed.trim();
        if (text.isEmpty()) {
            return null;
        }
        if (!text.contains("://")) {
            text = "http://" + text;
        }
        Uri uri = Uri.parse(text);
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost();
        if (host == null || host.isEmpty() || !(scheme.equals("http") || scheme.equals("https"))) {
            return null;
        }
        if (scheme.equals("http") && !onThisWifi(host)) {
            return null; // passwords must not cross the internet without https
        }
        int port = uri.getPort();
        if (port == -1 && scheme.equals("http")) {
            port = 5000;
        }
        return scheme + "://" + host.toLowerCase(Locale.ROOT) + (port == -1 ? "" : ":" + port);
    }

    /** Addresses that only exist inside a home, college or hotspot network. */
    private static boolean onThisWifi(String host) {
        if (host.equalsIgnoreCase("localhost")) {
            return true;
        }
        String[] parts = host.split("\\.");
        if (parts.length != 4) {
            return false;
        }
        int[] n = new int[4];
        try {
            for (int i = 0; i < 4; i++) {
                n[i] = Integer.parseInt(parts[i]);
                if (n[i] < 0 || n[i] > 255) {
                    return false;
                }
            }
        } catch (NumberFormatException error) {
            return false;
        }
        return n[0] == 10 || n[0] == 127 || (n[0] == 192 && n[1] == 168) || (n[0] == 172 && n[1] >= 16 && n[1] <= 31);
    }

    private void showOffline(int text) {
        message.setText(text);
        String current = portal();
        address.setText(current == null ? "" : current.replaceFirst("^http://", ""));
        offline.setVisibility(View.VISIBLE);
    }

    /** Save the address if it was changed, then open the portal. */
    private void connect() {
        String clean = cleanAddress(address.getText().toString());
        if (clean == null) {
            message.setText(R.string.bad_address);
            return;
        }
        if (!clean.equals(portal())) {
            getSharedPreferences(SAVED, MODE_PRIVATE).edit().putString("url", clean).apply();
            web.loadUrl(clean);
            return;
        }
        String url = web.getUrl();
        web.loadUrl(isPortal(url) ? url : clean);
    }

    /** Newer phones draw apps behind the status bar and keyboard, so leave room for them. */
    private void keepClearOfSystemBars(View root) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) {
            return;
        }
        root.setOnApplyWindowInsetsListener((view, all) -> {
            Insets used = all.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                    | WindowInsets.Type.ime());
            view.setPadding(used.left, used.top, used.right, used.bottom);
            return WindowInsets.CONSUMED;
        });
    }

    private View offlineScreen() {
        message = new TextView(this);
        message.setText(R.string.offline);
        message.setTextSize(18);
        message.setTextColor(Color.BLACK);
        message.setGravity(Gravity.CENTER);

        TextView label = new TextView(this);
        label.setText(R.string.address_label);
        label.setTextColor(Color.BLACK);

        address = new EditText(this);
        address.setHint(R.string.address_hint);
        address.setTextColor(Color.BLACK);
        address.setHintTextColor(Color.DKGRAY);
        address.setSingleLine(true);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setImeOptions(EditorInfo.IME_ACTION_GO);
        address.setOnEditorActionListener((view, action, event) -> {
            connect();
            return true;
        });
        address.setId(View.generateViewId());
        label.setLabelFor(address.getId()); // screen readers read the label with the box

        Button retry = new Button(this);
        retry.setText(R.string.retry);
        retry.setOnClickListener(view -> connect());

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.WHITE);
        int space = Math.round(24 * getResources().getDisplayMetrics().density);
        box.setPadding(space, space, space, space);
        box.addView(message);
        LinearLayout.LayoutParams wide = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        wide.topMargin = space;
        box.addView(label, wide);
        box.addView(address, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));
        LinearLayout.LayoutParams place = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        place.topMargin = space;
        box.addView(retry, place);
        return box;
    }

    private boolean isPortal(String url) {
        String home = portal();
        if (url == null || home == null) {
            return false;
        }
        Uri portal = Uri.parse(home);
        Uri other = Uri.parse(url);
        return portal.getScheme().equals(other.getScheme()) && portal.getAuthority().equals(other.getAuthority());
    }

    private void open(Intent intent) {
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException error) {
            Toast.makeText(this, R.string.cannot_open, Toast.LENGTH_LONG).show();
        }
    }

    /**
     * Save timetables, marks and attendance files in the phone's Downloads folder.
     * The app fetches the file itself, signed in as the same person, because the phone's
     * own download service can't reach a portal running on the computer.
     */
    private void download(String url, String disposition, String type) {
        if (!isPortal(url)) {
            Toast.makeText(this, R.string.cannot_open, Toast.LENGTH_LONG).show();
            return;
        }
        String cookie = CookieManager.getInstance().getCookie(url);
        Toast.makeText(this, getString(R.string.downloading, URLUtil.guessFileName(url, disposition, type)),
                Toast.LENGTH_SHORT).show();
        ContentResolver files = getContentResolver();
        new Thread(() -> {
            String message;
            Uri saved = null;
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL(url).openConnection();
                connection.setConnectTimeout(15000);
                connection.setReadTimeout(60000);
                if (cookie != null) {
                    connection.setRequestProperty("Cookie", cookie);
                }
                if (connection.getResponseCode() != HttpURLConnection.HTTP_OK) {
                    throw new IOException("The portal answered " + connection.getResponseCode());
                }
                String mime = connection.getContentType() != null ? connection.getContentType() : type;
                String name = URLUtil.guessFileName(url, connection.getHeaderField("Content-Disposition"), mime);
                ContentValues details = new ContentValues();
                details.put(MediaStore.Downloads.DISPLAY_NAME, name);
                details.put(MediaStore.Downloads.MIME_TYPE, mime.split(";")[0].trim());
                details.put(MediaStore.Downloads.IS_PENDING, 1);
                saved = files.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, details);
                if (saved == null) {
                    throw new IOException("The Downloads folder can't be used");
                }
                try (InputStream in = connection.getInputStream(); OutputStream out = files.openOutputStream(saved)) {
                    if (out == null) {
                        throw new IOException("The Downloads folder can't be used");
                    }
                    byte[] buffer = new byte[16384];
                    for (int read; (read = in.read(buffer)) != -1; ) {
                        out.write(buffer, 0, read);
                    }
                }
                details.clear();
                details.put(MediaStore.Downloads.IS_PENDING, 0);
                files.update(saved, details, null, null);
                message = getString(R.string.downloaded, name);
            } catch (IOException | RuntimeException error) {
                if (saved != null) {
                    files.delete(saved, null, null);
                }
                message = getString(R.string.download_failed);
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
            String text = message;
            runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_LONG).show());
        }).start();
    }

    private class Pages extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            if (isPortal(request.getUrl().toString())) {
                return false;
            }
            String scheme = request.getUrl().getScheme();
            if ("https".equals(scheme) || "http".equals(scheme) || "mailto".equals(scheme) || "tel".equals(scheme)) {
                open(new Intent(Intent.ACTION_VIEW, request.getUrl()));
            }
            return true;
        }

        @Override
        public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
            failed = false;
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame()) {
                failed = true;
                showOffline(R.string.offline);
            }
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (!failed) {
                offline.setVisibility(View.GONE);
            }
        }
    }

    /** Also lets the portal's "Are you sure?" questions appear. */
    private class Dialogs extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> result, FileChooserParams params) {
            if (waitingForFile != null) {
                waitingForFile.onReceiveValue(null);
            }
            waitingForFile = result;
            Intent pick = new Intent(Intent.ACTION_GET_CONTENT);
            pick.addCategory(Intent.CATEGORY_OPENABLE);
            pick.setType("*/*"); // phones often don't recognise .csv, so the portal checks the file itself
            try {
                startActivityForResult(pick, PICK_FILE);
                return true;
            } catch (ActivityNotFoundException error) {
                waitingForFile = null;
                return false;
            }
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == PICK_FILE && waitingForFile != null) {
            waitingForFile.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            waitingForFile = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack() && offline.getVisibility() != View.VISIBLE) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        web.saveState(state);
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }
}
