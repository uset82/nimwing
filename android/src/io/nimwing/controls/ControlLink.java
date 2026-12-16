package io.nimwing.controls;

import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** One connection per session. Only state codes, heartbeats, Pause and Stop cross it. */
final class ControlLink {
    private static byte[] digest(String text) throws NoSuchAlgorithmException {
        return MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.US_ASCII));
    }

    static void authenticate(InputStream in, OutputStream out, String token)
            throws IOException, NoSuchAlgorithmException {
        byte[] hello = new byte[32];
        new DataInputStream(in).readFully(hello);
        if (!MessageDigest.isEqual(digest("host/" + token), hello)) {
            throw new IOException("Unexpected peer");
        }
        out.write(digest("phone/" + token));
    }

    static String label(int state) throws IOException {
        switch (state) {
            case 'S': return "Starting";
            case 'R': return "Ready";
            case 'P': return "Paused";
            case 'V': return "Review";
            case 'A': return "Acting";
            default: throw new IOException("Unexpected state or closed connection");
        }
    }
}
