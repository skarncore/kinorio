package com.cinepick.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class PlaySchemeTest {

    @Test
    public void parsesQualityAndPcm() {
        PlayScheme pcm = PlayScheme.parse("cinepick://play/jf-1?pcm=1");
        assertTrue(pcm.pcm);
        assertNull(pcm.quality);
        assertEquals("jf-1", pcm.itemId);

        PlayScheme hq = PlayScheme.parse("cinepick://play/jf-1?quality=1080p5");
        assertFalse(hq.pcm);
        assertEquals("1080p5", hq.quality);
        assertEquals("jf-1", hq.itemId);
    }

    @Test
    public void ignoresUnknownQuality() {
        PlayScheme parsed = PlayScheme.parse("cinepick://play/jf-1?quality=4k");
        assertNull(parsed.quality);

        PlayScheme both = PlayScheme.parse(
                "cinepick://play/jf-1?pcm=1&quality=720p3");
        assertTrue(both.pcm);
        assertEquals("720p3", both.quality);
    }

    @Test
    public void buildsPlanQuery() {
        assertEquals("", PlayScheme.planQuery(false, null));
        assertEquals("?pcm=1", PlayScheme.planQuery(true, null));
        assertEquals("?quality=1080p8", PlayScheme.planQuery(false, "1080p8"));
        assertEquals("?pcm=1&quality=720p3", PlayScheme.planQuery(true, "720p3"));
        assertEquals("?pcm=1", PlayScheme.planQuery(true, "bad"));
    }

    @Test
    public void labelsQualities() {
        assertEquals("1080p · 8 Мбит/с", PlayScheme.qualityLabel("1080p8"));
        assertEquals("1080p · 5 Мбит/с", PlayScheme.qualityLabel("1080p5"));
        assertEquals("720p · 3 Мбит/с", PlayScheme.qualityLabel("720p3"));
        assertEquals("Оригинал", PlayScheme.qualityLabel(""));
    }
}
