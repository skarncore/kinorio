package com.cinepick.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import java.util.List;

import org.junit.Test;

public class TinyalsaAudioSinkTest {

    @Test
    public void spdifPrefersOpticalOverHdmiRoute() {
        String pcm = ""
                + "00-00: TDM-A-dummy-alsaPORT-pcm multicodec-0 :  : playback 1 : capture 1\n"
                + "00-03: PDM-dummy-alsaPORT-pdm dummy-3 :  : capture 1\n"
                + "00-04: SPDIF-dummy-alsaPORT-spdifb2hdmi dummy-4 :  : playback 1 : capture 1\n"
                + "00-05: SPDIF-B-dummy-alsaPORT-spdif dummy-5 :  : playback 1\n"
                + "01-00: USB Audio : USB Audio : capture 1\n";
        List<TinyalsaAudioSink.SpdifDevice> devices =
                TinyalsaAudioSink.parseSpdifDevices(pcm);
        assertEquals(2, devices.size());
        TinyalsaAudioSink.SpdifDevice best = devices.get(0);
        assertEquals(0, best.card);
        assertEquals(5, best.device);
        assertTrue(best.name.contains("SPDIF"));
    }

    @Test
    public void spdifOnCardOneStillWorks() {
        String pcm = "01-00: SPDIF-dummy-alsaPORT-spdif dummy-0 :  : playback 1\n";
        List<TinyalsaAudioSink.SpdifDevice> devices =
                TinyalsaAudioSink.parseSpdifDevices(pcm);
        assertEquals(1, devices.size());
        assertEquals(1, devices.get(0).card);
        assertEquals(0, devices.get(0).device);
    }

    @Test
    public void captureOnlySpdifIsIgnored() {
        String pcm = ""
                + "00-05: SPDIF-B-dummy-alsaPORT-spdif dummy-5 :  : capture 1\n"
                + "00-00: TDM-A-dummy-alsaPORT-pcm multicodec-0 :  : playback 1 : capture 1\n";
        assertTrue(TinyalsaAudioSink.parseSpdifDevices(pcm).isEmpty());
    }

    @Test
    public void missingOrEmptyPcmListGivesNoDevice() {
        assertTrue(TinyalsaAudioSink.parseSpdifDevices(null).isEmpty());
        assertTrue(TinyalsaAudioSink.parseSpdifDevices("").isEmpty());
    }

    @Test
    public void parsePcmStatusReadsOwnerAndHwPtr() {
        String status = ""
                + "state: RUNNING\n"
                + "owner_pid   : 14446\n"
                + "tstamp      : 1797754472.355612833\n"
                + "delay       : 3456\n"
                + "-----\n"
                + "hw_ptr      : 698112\n"
                + "appl_ptr    : 701568\n";
        TinyalsaAudioSink.PcmStatus parsed =
                TinyalsaAudioSink.parsePcmStatus(status);
        assertNotNull(parsed);
        assertEquals(14446L, parsed.ownerPid);
        assertEquals(698112L, parsed.hwPtr);
        assertEquals(null, TinyalsaAudioSink.parsePcmStatus("state: XRUN\n"));
    }

    @Test
    public void ac3_44100FrameSizeAndRate() {
        assertEquals(44100, TinyalsaAudioSink.ac3SampleRate(1));
        assertEquals(834, TinyalsaAudioSink.ac3FrameBytes(1, 20));
        assertEquals(836, TinyalsaAudioSink.ac3FrameBytes(1, 21));
        assertEquals(2506, TinyalsaAudioSink.ac3FrameBytes(1, 34));
        assertEquals(2508, TinyalsaAudioSink.ac3FrameBytes(1, 35));
        assertEquals(2786, TinyalsaAudioSink.ac3FrameBytes(1, 36));
        assertEquals(2788, TinyalsaAudioSink.ac3FrameBytes(1, 37));
        assertEquals(48000, TinyalsaAudioSink.ac3SampleRate(0));
        assertEquals(768, TinyalsaAudioSink.ac3FrameBytes(0, 20));
        assertEquals(0, TinyalsaAudioSink.ac3FrameBytes(3, 0));
        assertEquals(0, TinyalsaAudioSink.ac3FrameBytes(0, 38));
        assertEquals(0, TinyalsaAudioSink.ac3SampleRate(3));
    }

    @Test
    public void burstDurationDependsOnSampleRate() {
        assertEquals(32_000L, TinyalsaAudioSink.burstDurationUs(6144, 48000));
        assertEquals(34_829L, TinyalsaAudioSink.burstDurationUs(6144, 44100));
    }

    @Test
    public void malformedLinesAreSkipped() {
        String pcm = ""
                + "garbage\n"
                + "00-xx: SPDIF-broken :  : playback 1\n"
                + "00-05: SPDIF-B-dummy-alsaPORT-spdif dummy-5 :  : playback 1\n";
        List<TinyalsaAudioSink.SpdifDevice> devices =
                TinyalsaAudioSink.parseSpdifDevices(pcm);
        assertEquals(1, devices.size());
        assertNotNull(devices.get(0));
        assertEquals(0, devices.get(0).card);
        assertEquals(5, devices.get(0).device);
    }
}
