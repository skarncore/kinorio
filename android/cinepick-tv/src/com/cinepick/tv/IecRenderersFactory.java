package com.cinepick.tv;

import android.content.Context;

import androidx.media3.exoplayer.DefaultRenderersFactory;
import androidx.media3.exoplayer.audio.AudioSink;

/** AC-3 через tinyalsa/FIFO; PCM — штатным AudioSink. */
final class IecRenderersFactory extends DefaultRenderersFactory {
    IecRenderersFactory(Context context) {
        super(context);
    }

    @Override
    protected AudioSink buildAudioSink(Context context, boolean enableFloatOutput,
                                       boolean enableAudioTrackPlaybackParams) {
        return new TinyalsaAudioSink(context,
                super.buildAudioSink(context, enableFloatOutput, enableAudioTrackPlaybackParams));
    }
}
