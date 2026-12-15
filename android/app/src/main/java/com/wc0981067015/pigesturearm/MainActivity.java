package com.wc0981067015.pigesturearm;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    private static final String DEFAULT_ADDRESS = "http://192.168.133.46:5050";
    private WebView webView;
    private LinearLayout settingsView;
    private EditText addressInput;
    private EditText keyInput;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("console", MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        webView.setWebViewClient(new WebViewClient());
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));

        Button settingsButton = new Button(this);
        settingsButton.setText("設定");
        settingsButton.setAlpha(0.85f);
        FrameLayout.LayoutParams buttonParams = new FrameLayout.LayoutParams(-2, -2);
        buttonParams.gravity = Gravity.TOP | Gravity.END;
        root.addView(settingsButton, buttonParams);
        settingsButton.setOnClickListener(v -> showSettings());

        settingsView = buildSettingsView();
        root.addView(settingsView, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);

        String address = prefs.getString("address", DEFAULT_ADDRESS);
        String key = prefs.getString("key", "");
        addressInput.setText(address);
        keyInput.setText(key);
        if (key.isEmpty()) {
            showSettings();
        } else {
            openConsole(address, key);
        }
    }

    private LinearLayout buildSettingsView() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setGravity(Gravity.CENTER_VERTICAL);
        layout.setPadding(64, 64, 64, 64);
        layout.setBackgroundColor(Color.rgb(16, 24, 32));

        TextView title = new TextView(this);
        title.setText("機械手臂控制台");
        title.setTextColor(Color.WHITE);
        title.setTextSize(28);
        layout.addView(title);

        TextView hint = new TextView(this);
        hint.setText("輸入樹莓派控制台位址與存取碼。存取碼只保存在這支手機，不會上傳。");
        hint.setTextColor(Color.LTGRAY);
        hint.setPadding(0, 24, 0, 32);
        layout.addView(hint);

        addressInput = new EditText(this);
        addressInput.setHint("http://192.168.133.46:5050");
        addressInput.setTextColor(Color.WHITE);
        addressInput.setHintTextColor(Color.GRAY);
        addressInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        layout.addView(addressInput);

        keyInput = new EditText(this);
        keyInput.setHint("存取碼");
        keyInput.setTextColor(Color.WHITE);
        keyInput.setHintTextColor(Color.GRAY);
        keyInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        layout.addView(keyInput);

        Button connect = new Button(this);
        connect.setText("連線");
        connect.setOnClickListener(v -> {
            String address = addressInput.getText().toString().trim();
            String key = keyInput.getText().toString().trim();
            if (address.isEmpty() || key.isEmpty()) {
                Toast.makeText(this, "位址與存取碼都要填", Toast.LENGTH_SHORT).show();
                return;
            }
            if (!address.startsWith("http://") && !address.startsWith("https://")) {
                address = "http://" + address;
            }
            prefs.edit().putString("address", address).putString("key", key).apply();
            openConsole(address, key);
        });
        layout.addView(connect);
        return layout;
    }

    private void showSettings() {
        settingsView.setVisibility(View.VISIBLE);
    }

    private void openConsole(String address, String key) {
        settingsView.setVisibility(View.GONE);
        String base = address.endsWith("/") ? address.substring(0, address.length() - 1) : address;
        webView.loadUrl(base + "/?key=" + Uri.encode(key));
    }

    @Override
    public void onBackPressed() {
        if (settingsView.getVisibility() == View.VISIBLE) {
            settingsView.setVisibility(View.GONE);
        } else if (webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
