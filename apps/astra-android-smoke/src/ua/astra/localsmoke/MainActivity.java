package ua.astra.localsmoke;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class MainActivity extends Activity {
    private int count;
    private TextView counter;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        count = state == null ? 0 : state.getInt("count");
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setGravity(Gravity.CENTER);
        counter = new TextView(this);
        counter.setTextSize(24);
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setText("Додати +1");
        button.setOnClickListener(view -> { count++; render(); });
        content.addView(counter);
        content.addView(button);
        setContentView(content);
        render();
    }

    private void render() { counter.setText("Натискань: " + count); }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putInt("count", count);
        super.onSaveInstanceState(state);
    }
}
