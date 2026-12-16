package io.nimwing.controls;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.HexFormat;

/** JVM check of the APK's actual handshake using independent Python test vectors. */
class ControlLinkTest {
    public static void main(String[] args) throws Exception {
        var hex = HexFormat.of();
        byte[] hello = hex.parseHex("bbbb0b7e77b8cc39af0f9e980115d10722c3db2daae98d6917485bdbce9ce95b");
        String expected = "5ca38ef4451df55ec309f18faaf5b45935c187a2f09cebcbee71fffa9da92b04";
        var output = new ByteArrayOutputStream();
        String token = "0".repeat(64);
        ControlLink.authenticate(new ByteArrayInputStream(hello), output, token);
        if (!hex.formatHex(output.toByteArray()).equals(expected)) throw new AssertionError();
        output.reset();
        hello[0] ^= 1;
        try {
            ControlLink.authenticate(new ByteArrayInputStream(hello), output, token);
            throw new AssertionError("Bad peer accepted");
        } catch (IOException rejected) {
            if (output.size() != 0) throw new AssertionError("Sent proof to an unverified peer");
        }
        StringBuilder states = new StringBuilder();
        for (char c : "SRVAP".toCharArray()) states.append(ControlLink.label(c));
        if (!states.toString().equals("StartingReadyReviewActingPaused")) throw new AssertionError();
        System.out.println("Verified Android session protocol");
    }
}
