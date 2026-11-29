/*
 * Copyright (C) 2024-2026 Podroid contributors
 *
 * USB passthrough for the UML backend.
 *
 * UML has no QMP, so the QEMU fd-passthrough path is unavailable. Instead the
 * app spawns libpodroid-usbipd.so (see podroid-usbipd.c), a small USB/IP
 * server speaking to the guest's usbip-vhci over SLIRP (guest reaches the
 * host's loopback at 10.0.2.2:3240). The server never opens a device by path:
 * it listens on an abstract-namespace unix socket and we hand it the
 * UsbManager-granted usbdevfs fd as SCM_RIGHTS — the same privilege boundary
 * QEMU's add-fd path uses.
 *
 * One usbipd per device: the first attached device listens on 3240, the next
 * on 3241, and so on. The guest picks its target with `usbip attach -r
 * 10.0.2.2 -b <busid>` after `usbip list -r 10.0.2.2`, which shows each
 * server's single device.
 */
package com.excp.podroid.engine.usb

import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbManager
import android.net.LocalSocket
import android.net.LocalSocketAddress
import android.os.ParcelFileDescriptor
import android.util.Log
import java.io.File

/**
 * Manages the usbipd process pool for one UML VM session. Owned by
 * [UsbPassthroughManager]; lifecycle matches the VM's Running state.
 */
class UmlUsbBridge(
    private val nativeDir: File,
    private val usbManager: UsbManager,
) {
    private class Server(
        val process: Process,
        val port: Int,
    )

    private val servers = mutableListOf<Server>()
    private var nextPort = BASE_PORT

    /** Total number of devices currently exported to the guest. */
    val deviceCount: Int get() = servers.size

    /**
     * Spawn a usbipd for `device`, hand it the granted fd, and return the
     * TCP port the guest should `usbip attach` to (relative to 10.0.2.2).
     * Leaves `connection` open; the caller keeps it alive until [releaseAll]
     * or detach — closing it would kill usbipd's ioctls.
     */
    fun attach(device: UsbDevice, connection: UsbDeviceConnection): Int? {
        val exe = File(nativeDir, USBIPD)
        if (!exe.exists()) {
            Log.w(TAG, "$USBIPD not packaged — USB passthrough unavailable")
            return null
        }
        val controlName = "podroid_usbipd_$nextPort"
        val port = nextPort

        val process = try {
            ProcessBuilder(
                exe.absolutePath,
                // '@' prefix = abstract namespace (podroid-usbipd.c receive_fd)
                "-c", "@$controlName",
                "-l", "127.0.0.1:$port",
                "-d",
            ).start()
        } catch (e: Exception) {
            Log.w(TAG, "cannot spawn usbipd", e)
            return null
        }

        try {
            // usbipd binds + listens as its first action; connect and push the
            // granted fd with SCM_RIGHTS, exactly like the QMP add-fd path
            // does for QEMU (QmpClient.setFileDescriptorsForSend).
            val sock = LocalSocket()
            sock.connect(LocalSocketAddress(controlName, LocalSocketAddress.Namespace.ABSTRACT))
            // fromFd() dups the UsbDeviceConnection fd into one we own; once
            // sendFd copies it into usbipd's table we close the dup. The
            // UsbDeviceConnection itself stays open until detach/stop.
            val pfd = ParcelFileDescriptor.fromFd(connection.fileDescriptor)
            try {
                sock.setFileDescriptorsForSend(arrayOf(pfd.fileDescriptor))
                sock.outputStream.write(0)
                sock.outputStream.flush()
            } finally {
                runCatching { pfd.close() }
                runCatching { sock.close() }
            }
        } catch (e: Exception) {
            Log.w(TAG, "fd handover to usbipd failed for ${device.deviceName}", e)
            process.destroy()
            return null
        }

        servers.add(Server(process, port))
        Log.i(TAG, "usbipd exporting ${device.deviceName} on 127.0.0.1:$port")
        return port
    }

    /** Tear down every usbipd; called when the VM leaves the Running state. */
    fun releaseAll() {
        for (s in servers) {
            runCatching { s.process.destroy() }
        }
        servers.clear()
        nextPort = BASE_PORT
    }

    companion object {
        private const val TAG = "UmlUsbBridge"
        private const val USBIPD = "libpodroid-usbipd.so"
        private const val BASE_PORT = 3240
    }
}
