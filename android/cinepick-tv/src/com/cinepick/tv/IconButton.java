package com.cinepick.tv;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.view.View;

/**
 * Кнопка-значок пульта: рисуем сами, без drawable-ресурсов.
 *
 * На телевизоре важны крупный фокус и предсказуемые размеры, поэтому фигуры
 * строятся от центра и масштабируются по короткой стороне вью.
 */
final class IconButton extends View {

    static final int PLAY = 1;
    static final int PAUSE = 2;
    static final int PREV = 3;
    static final int NEXT = 4;
    static final int SUBTITLES = 5;
    static final int AUDIO = 6;
    static final int EPISODES = 7;
    static final int QUALITY = 8;

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final RectF rect = new RectF();
    private int kind = PLAY;

    IconButton(Context context, int kind, int sizePx) {
        super(context);
        this.kind = kind;
        setFocusable(true);
        setClickable(true);
        setLayoutParams(new android.widget.LinearLayout.LayoutParams(sizePx, sizePx));
    }

    void setKind(int kind) {
        if (this.kind != kind) {
            this.kind = kind;
            invalidate();
        }
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float w = getWidth();
        float h = getHeight();
        float cx = w / 2f;
        float cy = h / 2f;
        float s = Math.min(w, h) * 0.30f;

        if (isFocused()) {
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0x33E0B23C);
            canvas.drawCircle(cx, cy, Math.min(w, h) * 0.48f, paint);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(s * 0.20f);
            paint.setColor(0xFFE0B23C);
            canvas.drawCircle(cx, cy, Math.min(w, h) * 0.46f, paint);
        }

        int color = isEnabled() ? 0xFFFFFFFF : 0x55FFFFFF;
        paint.setColor(color);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);

        switch (kind) {
            case PAUSE:
                paint.setStyle(Paint.Style.FILL);
                float bar = s * 0.55f;
                float gap = s * 0.55f;
                rect.set(cx - gap / 2f - bar, cy - s * 1.15f,
                        cx - gap / 2f, cy + s * 1.15f);
                canvas.drawRoundRect(rect, s * 0.18f, s * 0.18f, paint);
                rect.set(cx + gap / 2f, cy - s * 1.15f,
                        cx + gap / 2f + bar, cy + s * 1.15f);
                canvas.drawRoundRect(rect, s * 0.18f, s * 0.18f, paint);
                break;
            case PREV:
            case NEXT: {
                boolean next = kind == NEXT;
                paint.setStyle(Paint.Style.FILL);
                float sign = next ? 1f : -1f;
                float tipX = cx + sign * s * 1.05f;
                float baseX = cx - sign * s * 0.35f;
                path.reset();
                path.moveTo(baseX, cy - s * 0.95f);
                path.lineTo(baseX, cy + s * 0.95f);
                path.lineTo(tipX, cy);
                path.close();
                canvas.drawPath(path, paint);
                rect.set(next ? cx + s * 1.25f : cx - s * 1.55f, cy - s * 1.05f,
                        next ? cx + s * 1.55f : cx - s * 1.25f, cy + s * 1.05f);
                canvas.drawRoundRect(rect, s * 0.15f, s * 0.15f, paint);
                break;
            }
            case SUBTITLES:
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(s * 0.20f);
                rect.set(cx - s * 1.55f, cy - s * 1.05f, cx + s * 1.55f, cy + s * 1.05f);
                canvas.drawRoundRect(rect, s * 0.30f, s * 0.30f, paint);
                paint.setStyle(Paint.Style.FILL);
                rect.set(cx - s * 0.95f, cy - s * 0.55f, cx - s * 0.10f, cy - s * 0.20f);
                canvas.drawRoundRect(rect, s * 0.10f, s * 0.10f, paint);
                rect.set(cx + s * 0.20f, cy - s * 0.55f, cx + s * 1.05f, cy - s * 0.20f);
                canvas.drawRoundRect(rect, s * 0.10f, s * 0.10f, paint);
                rect.set(cx - s * 0.95f, cy + s * 0.20f, cx + s * 0.45f, cy + s * 0.55f);
                canvas.drawRoundRect(rect, s * 0.10f, s * 0.10f, paint);
                break;
            case AUDIO: {
                // облачко с буквой «А»: это выбор перевода, а не громкость
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(s * 0.18f);
                rect.set(cx - s * 1.45f, cy - s * 1.10f, cx + s * 1.45f, cy + s * 0.55f);
                canvas.drawRoundRect(rect, s * 0.45f, s * 0.45f, paint);
                paint.setStyle(Paint.Style.FILL);
                path.reset();
                path.moveTo(cx - s * 0.70f, cy + s * 0.51f);
                path.lineTo(cx - s * 0.95f, cy + s * 1.15f);
                path.lineTo(cx - s * 0.15f, cy + s * 0.51f);
                path.close();
                canvas.drawPath(path, paint);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTextSize(s * 1.15f);
                paint.setFakeBoldText(true);
                Paint.FontMetrics metrics = paint.getFontMetrics();
                float baseline = cy - s * 0.28f - (metrics.ascent + metrics.descent) / 2f;
                canvas.drawText("А", cx, baseline, paint);
                paint.setFakeBoldText(false);
                paint.setTextAlign(Paint.Align.LEFT);
                break;
            }
            case EPISODES:
                // список: три строки с маркерами — выбор сезона и серии
                paint.setStyle(Paint.Style.FILL);
                {
                    float row = s * 0.95f;
                    float lineHeight = s * 0.28f;
                    for (int index = -1; index <= 1; index++) {
                        float y = cy + index * row;
                        rect.set(cx - s * 1.35f, y - lineHeight / 2f,
                                cx - s * 0.95f, y + lineHeight / 2f);
                        canvas.drawRoundRect(rect, lineHeight / 2f, lineHeight / 2f, paint);
                        rect.set(cx - s * 0.55f, y - lineHeight / 2f,
                                cx + s * 1.35f, y + lineHeight / 2f);
                        canvas.drawRoundRect(rect, lineHeight / 2f, lineHeight / 2f, paint);
                    }
                }
                break;
            case QUALITY:
                // рамка с «HD» — выбор качества потока
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(s * 0.18f);
                rect.set(cx - s * 1.55f, cy - s * 0.95f,
                        cx + s * 1.55f, cy + s * 0.95f);
                canvas.drawRoundRect(rect, s * 0.35f, s * 0.35f, paint);
                paint.setStyle(Paint.Style.FILL);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTextSize(s * 1.05f);
                paint.setFakeBoldText(true);
                Paint.FontMetrics metrics = paint.getFontMetrics();
                float baseline = cy - (metrics.ascent + metrics.descent) / 2f;
                canvas.drawText("HD", cx, baseline, paint);
                paint.setFakeBoldText(false);
                paint.setTextAlign(Paint.Align.LEFT);
                break;
            case PLAY:
            default:
                paint.setStyle(Paint.Style.FILL);
                path.reset();
                path.moveTo(cx - s * 0.70f, cy - s * 1.10f);
                path.lineTo(cx - s * 0.70f, cy + s * 1.10f);
                path.lineTo(cx + s * 1.05f, cy);
                path.close();
                canvas.drawPath(path, paint);
                break;
        }
    }
}
