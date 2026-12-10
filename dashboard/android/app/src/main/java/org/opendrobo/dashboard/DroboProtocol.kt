package org.opendrobo.dashboard

import java.io.DataInputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.TimeZone

enum class FirmwareTier(val label: String, val shortBadge: String, val isCustom: Boolean) {
    STOCK("Stock Official Firmware", "STOCK FW", false),
    V1("OpenDrobo Custom v1 (CmdID 51)", "CUSTOM v1", true),
    V2_BAYS("OpenDrobo Custom v2 (5-Bay + SSH)", "CUSTOM v2", true),
    V2_FULL("OpenDrobo Custom v2 (Full 17-LED + SSH)", "v2 FULL", true),
    V3_HARDENED("OpenDrobo Custom v3 (Hardened + 17-LED + Boot Cylon + UPS/SSH)", "v3 HARDENED", true),
}

enum class LedColor(val vxBits: Int, val cliName: String) {
    AMBER(0, "amber"),
    RED(1, "red"),
    GREEN(2, "green"),
    OFF(3, "off");

    fun next(): LedColor = when (this) {
        OFF -> GREEN
        GREEN -> AMBER
        AMBER -> RED
        RED -> OFF
    }
}

data class LedFrame(
    val blueMask: Int,
    val bays: List<LedColor>,
    val power: LedColor = LedColor.GREEN,
    val activity: Boolean = false,
    val brightness: Int = 26,
    val delayScale: Double = 1.0,
    val label: String = "",
)

data class DriveSlot(
    val slot: Int,
    val health: String,
    val make: String,
    val capacityBytes: Long,
    val tempC: String,
    val errors: String,
)

data class DroboStatus(
    val host: String,
    val isDemo: Boolean = false,
    val model: String = "Drobo 5N",
    val name: String = "Drobo",
    val serial: String = "",
    val firmware: String = "?",
    val uptime: String = "?",
    val capTotal: Long = 0L,
    val capUsed: Long = 0L,
    val capFree: Long = 0L,
    val cmd51Unlocked: Boolean = false,
    val v2BaysUnlocked: Boolean = false,
    val v2ActivityUnlocked: Boolean = false,
    val v3Hardened: Boolean = false,
    val sshOpen: Boolean = false,
    val acMv: Int? = null,
    val batteryMv: Int? = null,
    val cpuTempC: Int? = null,
    val pmuTempC: Int? = null,
    val fanSpeed: Int? = null,
    val slots: List<DriveSlot> = emptyList(),
    val panel: LedFrame = LedFrame(0, List(5) { LedColor.OFF }),
) {
    val firmwareTier: FirmwareTier
        get() = when {
            cmd51Unlocked && v3Hardened -> FirmwareTier.V3_HARDENED
            cmd51Unlocked && v2BaysUnlocked && v2ActivityUnlocked -> FirmwareTier.V2_FULL
            cmd51Unlocked && v2BaysUnlocked -> FirmwareTier.V2_BAYS
            cmd51Unlocked -> FirmwareTier.V1
            else -> FirmwareTier.STOCK
        }

    val isPulledBadFirmware: Boolean
        get() = firmware.trim().startsWith("4.3.0") || firmware.trim().startsWith("4.3.1")
}

data class FramePacket(
    val magic: String,
    val cmd: Int,
    val status: Int,
    val payload: ByteArray,
)

/**
 * Direct LAN UDP 5002 + TCP 5000 + TCP 5001 (`DRINETTM` / `DRINASD`) client for Drobo 5N / 5N2.
 * Mirrors the live-hardware-verified OpenDroboProject Python implementation (`drobo5n_leds.py`).
 */
class DroboSession(private val host: String, private val timeoutMs: Int = 8000) : AutoCloseable {
    private var notifySock: Socket? = null
    private var cmdSock: Socket? = null
    var esaid: String = ""
        private set
    var lastUpdateXml: String = ""
        private set

    fun connect() {
        val localIp = resolveLocalIp(host)
        sendDiscovery(localIp, host)

        val ns = Socket()
        ns.soTimeout = timeoutMs
        if (localIp != null) {
            runCatching { ns.bind(InetSocketAddress(localIp, 0)) }
        }
        try {
            ns.connect(InetSocketAddress(host, 5000), timeoutMs)
        } catch (e: Exception) {
            throw RuntimeException("TCP 5000 notify connect failed: ${e.message}", e)
        }
        notifySock = ns
        val nIn = DataInputStream(ns.getInputStream())
        try {
            for (attempt in 0 until 6) {
                val fr = readFrame(nIn)
                val txt = String(fr.payload, Charsets.UTF_8)
                if (txt.contains("<ESATMUpdate>")) {
                    lastUpdateXml = txt
                    esaid = extractTag(txt, "mSerial")
                    break
                }
            }
        } catch (e: Exception) {
            throw RuntimeException("TCP 5000 waiting for <ESATMUpdate>: ${e.message}", e)
        }

        // Open TCP 5001 command channel (if Drobo hasn't registered our UDP 5002 yet, re-announce once and retry)
        var cs = Socket()
        var connected5001 = false
        var lastErr: Exception? = null
        for (tryIdx in 0 until 2) {
            cs = Socket()
            cs.soTimeout = timeoutMs
            if (localIp != null) {
                runCatching { cs.bind(InetSocketAddress(localIp, 0)) }
            }
            try {
                cs.connect(InetSocketAddress(host, 5001), timeoutMs)
                connected5001 = true
                break
            } catch (e: Exception) {
                lastErr = e
                runCatching { cs.close() }
                if (tryIdx == 0) {
                    sendDiscovery(localIp, host)
                }
            }
        }
        if (!connected5001) {
            throw RuntimeException("TCP 5001 command connect failed: ${lastErr?.message}", lastErr)
        }
        cmdSock = cs
        cs.getOutputStream().write(buildLoginFrame(esaid))
        cs.getOutputStream().flush()

        val cIn = DataInputStream(cs.getInputStream())
        try {
            for (attempt in 0 until 4) {
                val fr = readFrame(cIn)
                if (fr.cmd == 0x87) break
            }
        } catch (e: Exception) {
            throw RuntimeException("TCP 5001 login ACK (0x87): ${e.message}", e)
        }
    }

    fun sendTmCmd(cmdId: Int, innerXml: String = ""): String {
        val cs = cmdSock ?: error("Not connected")
        cs.getOutputStream().write(buildTmCmdFrame(cmdId, innerXml, esaid))
        cs.getOutputStream().flush()
        val cIn = DataInputStream(cs.getInputStream())
        for (attempt in 0 until 6) {
            val fr = readFrame(cIn)
            if (fr.cmd == 0x8A && fr.payload.isNotEmpty()) {
                return String(fr.payload, Charsets.UTF_8).trimEnd('\u0000')
            }
        }
        return ""
    }

    fun sendEsaCommand(command: String): String {
        val escaped = command
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        return extractResultDetails(sendTmCmd(51, "<Params><ESACommand>$escaped</ESACommand></Params>"))
    }

    fun detectV2(): Triple<Boolean, Boolean, Boolean> {
        val txt = sendEsaCommand("ledtest")
        val isOdpCf = txt.contains("[ODP-CF")
        val isV3 = isOdpCf || txt.contains("[v3]")
        val hasBays = isV3 || txt.contains("[v2]") || txt.contains("bays <hex")
        val hasAct = isOdpCf || txt.contains("hex14") || txt.contains("bays <hex")
        return Triple(hasBays, hasAct, isV3)
    }

    fun syncTime(): String {
        val nowSec = System.currentTimeMillis() / 1000L
        val gmtMin = TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 60000
        return sendTmCmd(82, "<Params><Time>$nowSec</Time><GMTOffset>$gmtMin</GMTOffset></Params>")
    }

    fun restoreStockLeds(restoreBays: Boolean) {
        sendEsaCommand("ledseq capacity stop")
        sendEsaCommand("ledseq power stop")
        sendEsaCommand("ledLevel 50")
        if (restoreBays) {
            sendEsaCommand("ledtest bays 1fff")
            sendEsaCommand("toggleNightMode")
            Thread.sleep(150)
            sendEsaCommand("toggleNightMode")
        }
    }

    override fun close() {
        runCatching { cmdSock?.close() }
        runCatching { notifySock?.close() }
        cmdSock = null
        notifySock = null
    }

    companion object {
        fun encodeBayMask(bays: List<LedColor>, activity: Boolean? = null): Int {
            var mask = 0xC00
            for (i in 0 until minOf(5, bays.size)) {
                mask = mask or (bays[i].vxBits shl (i * 2))
            }
            if (activity != null) {
                mask = mask or 0x1000
                if (activity) mask = mask or 0x2000
            }
            return mask
        }

        fun pmuToEsaLevel(level0to31: Int): Int {
            val clamped = level0to31.coerceIn(0, 31)
            return (1 + ((clamped / 31.0) * 63.0)).toInt().coerceIn(1, 64)
        }

        fun probeTcpPort(host: String, port: Int = 22, timeoutMs: Int = 1200): Boolean = runCatching {
            Socket().use { it.connect(InetSocketAddress(host, port), timeoutMs) }
            true
        }.getOrDefault(false)

        fun fetchStatus(host: String): DroboStatus {
            val cleanHost = host.trim()
            if (cleanHost.equals("demo-stock", ignoreCase = true)) {
                return demoStatus(FirmwareTier.STOCK)
            }
            if (cleanHost.equals("demo-v1", ignoreCase = true)) {
                return demoStatus(FirmwareTier.V1)
            }
            if (cleanHost.equals("demo-v3", ignoreCase = true)) {
                return demoStatus(FirmwareTier.V3_HARDENED)
            }
            if (cleanHost.equals("demo", ignoreCase = true) || cleanHost.isEmpty()) {
                return demoStatus(FirmwareTier.V3_HARDENED)
            }
            val sshOpen = probeTcpPort(cleanHost, 22)
            DroboSession(cleanHost).use { session ->
                session.connect()
                val xml = session.lastUpdateXml
                val model = extractTag(xml, "mModel").ifEmpty { "Drobo 5N" }
                val name = extractTag(xml, "mName").ifEmpty { extractTag(xml, "mDroboName") }.ifEmpty { "Drobo" }
                val serial = extractTag(xml, "mSerial").uppercase()
                val fw = extractTag(xml, "mVersion").ifEmpty { "?" }
                val capTotal = extractTag(xml, "mTotalCapacityProtected").toLongOrNull() ?: 0L
                val capUsed = extractTag(xml, "mUsedCapacityProtected").toLongOrNull() ?: 0L
                val capFree = extractTag(xml, "mFreeCapacityProtected").toLongOrNull() ?: 0L
                val slots = parseSlots(xml)

                val sysReply = runCatching { unescapeXml(session.sendTmCmd(61)) }.getOrDefault("")
                val uptimeSec = Regex("<UpTime>\\s*(\\d+)\\s*</UpTime>").find(sysReply)?.groupValues?.get(1)?.toLongOrNull()
                val uptimeStr = uptimeSec?.let { fmtUptime(it) } ?: "?"

                val ledmanReply = runCatching {
                    session.sendTmCmd(51, "<Params><ESACommand>ledman</ESACommand></Params>")
                }.getOrDefault("")
                val cmd51Ok = ledmanReply.contains("LEDMan") || ledmanReply.contains("showLEDCommandHandler") || ledmanReply.contains("<Result>0</Result>")

                var v2Bays = false
                var v2Act = false
                var isV3 = false
                var acMv: Int? = null
                var battMv: Int? = null
                var cpuC: Int? = null
                var pmuC: Int? = null
                var fan: Int? = null

                if (cmd51Ok) {
                    val (b, a, v3) = runCatching { session.detectV2() }.getOrDefault(Triple(false, false, false))
                    v2Bays = b
                    v2Act = a
                    isV3 = v3
                    val battTxt = runCatching { session.sendEsaCommand("showBattState") }.getOrDefault("")
                    acMv = Regex("AC\\s+rail\\s*=\\s*(\\d+)\\s*mV", RegexOption.IGNORE_CASE).find(battTxt)?.groupValues?.get(1)?.toIntOrNull()
                    battMv = Regex("battery\\s*=\\s*(\\d+)\\s*mV", RegexOption.IGNORE_CASE).find(battTxt)?.groupValues?.get(1)?.toIntOrNull()

                    val tempTxt = runCatching { session.sendEsaCommand("showPMUTemps") }.getOrDefault("")
                    cpuC = Regex("CPU\\s+Core\\s+Temp\\s*=\\s*(-?\\d+)\\s*C", RegexOption.IGNORE_CASE).find(tempTxt)?.groupValues?.get(1)?.toIntOrNull()
                    pmuC = Regex("PMU\\s+Core\\s+Temp\\s*=\\s*(-?\\d+)\\s*C", RegexOption.IGNORE_CASE).find(tempTxt)?.groupValues?.get(1)?.toIntOrNull()
                    fan = Regex("Fan\\s+speed\\s*=\\s*(\\d+)", RegexOption.IGNORE_CASE).find(tempTxt)?.groupValues?.get(1)?.toIntOrNull()
                }

                val bayColors = MutableList(5) { LedColor.OFF }
                slots.take(5).forEachIndexed { idx, s ->
                    bayColors[idx] = when (s.health) {
                        "Good", "Healed" -> LedColor.GREEN
                        "Warning" -> LedColor.AMBER
                        "Failed" -> LedColor.RED
                        else -> LedColor.OFF
                    }
                }
                if (bayColors.all { it == LedColor.OFF }) bayColors[0] = LedColor.RED
                val blueCount = if (capTotal > 0L) ((capUsed * 10L) / capTotal).toInt().coerceIn(0, 10) else 0
                val blueMask = if (blueCount > 0) ((1 shl blueCount) - 1) else 0

                return DroboStatus(
                    host = cleanHost,
                    model = model,
                    name = name,
                    serial = serial,
                    firmware = fw,
                    uptime = uptimeStr,
                    capTotal = capTotal,
                    capUsed = capUsed,
                    capFree = capFree,
                    cmd51Unlocked = cmd51Ok,
                    v2BaysUnlocked = v2Bays,
                    v2ActivityUnlocked = v2Act,
                    v3Hardened = isV3,
                    sshOpen = sshOpen,
                    acMv = acMv,
                    batteryMv = battMv,
                    cpuTempC = cpuC,
                    pmuTempC = pmuC,
                    fanSpeed = fan,
                    slots = slots,
                    panel = LedFrame(blueMask, bayColors, LedColor.GREEN, false, 25, label = "Live Status"),
                )
            }
        }

        fun demoStatus(tier: FirmwareTier = FirmwareTier.V3_HARDENED): DroboStatus {
            val isCmd51 = tier != FirmwareTier.STOCK
            val isV2Bays = tier == FirmwareTier.V2_BAYS || tier == FirmwareTier.V2_FULL || tier == FirmwareTier.V3_HARDENED
            val isV2Act = tier == FirmwareTier.V2_FULL || tier == FirmwareTier.V3_HARDENED
            val isV3 = tier == FirmwareTier.V3_HARDENED
            val isSsh = isV2Bays
            return DroboStatus(
                host = if (tier == FirmwareTier.STOCK) "demo-stock" else "demo",
                isDemo = true,
                model = "Drobo 5N (Demo — ${tier.shortBadge})",
                name = "OpenDrobo-Lab",
                serial = "DRB134201A0DEMO",
                firmware = "4.2.1-8.123.114095",
                uptime = "4d 11h 28m",
                capTotal = 4_000_000_000_000L,
                capUsed = 1_850_000_000_000L,
                capFree = 2_150_000_000_000L,
                cmd51Unlocked = isCmd51,
                v2BaysUnlocked = isV2Bays,
                v2ActivityUnlocked = isV2Act,
                v3Hardened = isV3,
                sshOpen = isSsh,
                acMv = if (isCmd51) 12145 else null,
                batteryMv = if (isCmd51) 4120 else null,
                cpuTempC = if (isCmd51) 54 else null,
                pmuTempC = if (isCmd51) 42 else null,
                fanSpeed = if (isCmd51) 1 else null,
                slots = listOf(
                    DriveSlot(0, "Good", "WDC WD20EFRX", 2_000_398_934_016L, "31", "0"),
                    DriveSlot(1, "Good", "ST2000DM008", 2_000_398_934_016L, "30", "0"),
                    DriveSlot(2, "Good", "WDC WD10EZRX", 1_000_204_886_016L, "32", "0"),
                    DriveSlot(3, "Warning", "Hitachi HDS721050", 500_107_862_016L, "34", "0"),
                    DriveSlot(4, "empty", "", 0L, "", "0"),
                ),
                panel = LedFrame(
                    blueMask = 0x01F,
                    bays = listOf(LedColor.GREEN, LedColor.GREEN, LedColor.GREEN, LedColor.AMBER, LedColor.OFF),
                    power = LedColor.GREEN,
                    activity = isV2Act,
                    brightness = 26,
                    label = tier.label,
                ),
            )
        }

        private fun resolveLocalIp(host: String): InetAddress? = runCatching {
            DatagramSocket().use { s ->
                s.connect(InetAddress.getByName(host), 5002)
                val addr = s.localAddress
                if (addr.isAnyLocalAddress || addr.isLoopbackAddress) null else addr
            }
        }.getOrNull()

        private fun sendDiscovery(localIp: InetAddress?, host: String) {
            val pkt = ByteArray(306)
            "DRINETTM".toByteArray(Charsets.US_ASCII).copyInto(pkt, 0)
            pkt[12] = 0xC0.toByte()
            val sid = "76801a8c0-${System.currentTimeMillis() / 1000}".toByteArray(Charsets.US_ASCII)
            sid.copyInto(pkt, 17, 0, minOf(sid.size, 32))

            val subnetBcast = localIp?.hostAddress?.let { ip ->
                val parts = ip.split(".")
                if (parts.size == 4) "${parts[0]}.${parts[1]}.${parts[2]}.255" else "192.168.1.255"
            } ?: "192.168.1.255"

            // Bind UDP discovery to the exact Wi-Fi/LAN source IP used for TCP 5000/5001
            val udp = if (localIp != null) {
                runCatching { DatagramSocket(InetSocketAddress(localIp, 0)) }.getOrElse { DatagramSocket() }
            } else {
                DatagramSocket()
            }
            udp.use { sock ->
                sock.broadcast = true
                for (pulse in 0 until 4) {
                    for (dst in listOf("255.255.255.255", subnetBcast, host)) {
                        runCatching {
                            val addr = InetAddress.getByName(dst)
                            sock.send(DatagramPacket(pkt, pkt.size, addr, 5002))
                        }
                    }
                    Thread.sleep(200)
                }
            }
        }

        private fun buildLoginFrame(esaid: String): ByteArray {
            val body = ByteArray(220)
            val raw = esaid.toByteArray(Charsets.US_ASCII)
            val len = minOf(raw.size, 20)
            raw.copyInto(body, 0, 0, len)
            raw.copyInto(body, 20, 0, len)
            return packFrame(0x07, body)
        }

        private fun buildTmCmdFrame(cmdId: Int, innerXml: String, esaid: String): ByteArray {
            val esaTag = if (esaid.isNotEmpty()) "<ESAID>$esaid</ESAID>" else ""
            val xml = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>" +
                "<TMCmd><CmdID>$cmdId</CmdID>$innerXml$esaTag</TMCmd>\u0000"
            return packFrame(0x0A, xml.toByteArray(Charsets.UTF_8))
        }

        private fun packFrame(cmd: Int, payload: ByteArray): ByteArray {
            val buf = ByteBuffer.allocate(16 + payload.size).order(ByteOrder.BIG_ENDIAN)
            buf.put("DRINETTM".toByteArray(Charsets.US_ASCII))
            buf.put(cmd.toByte())
            buf.put(0x01)
            buf.put(0x00)
            buf.put(0x00)
            buf.putInt(payload.size)
            buf.put(payload)
            return buf.array()
        }

        private fun readFrame(input: DataInputStream): FramePacket {
            val hdr = ByteArray(16)
            input.readFully(hdr)
            val magic = String(hdr, 0, 8, Charsets.US_ASCII)
            val cmd = hdr[8].toInt() and 0xFF
            val status = hdr[10].toInt() and 0xFF
            val len = ByteBuffer.wrap(hdr, 12, 4).order(ByteOrder.BIG_ENDIAN).int
            val payload = ByteArray(maxOf(0, len))
            if (len > 0) input.readFully(payload)
            return FramePacket(magic, cmd, status, payload)
        }

        private fun extractTag(xml: String, tag: String): String =
            Regex("<$tag>([^<]*)</$tag>").find(xml)?.groupValues?.get(1)?.trim() ?: ""

        private fun extractResultDetails(xml: String): String {
            val m = Regex("<ResultDetails>(.*?)</ResultDetails>", setOf(RegexOption.DOT_MATCHES_ALL)).find(xml)
            return unescapeXml(m?.groupValues?.get(1) ?: xml).trim()
        }

        private fun unescapeXml(s: String): String = s
            .replace("&apos;", "'")
            .replace("&quot;", "\"")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&amp;", "&")

        private fun fmtUptime(secs: Long): String {
            val d = secs / 86400
            val h = (secs % 86400) / 3600
            val m = (secs % 3600) / 60
            return "${d}d ${h.toString().padStart(2, '0')}h ${m.toString().padStart(2, '0')}m"
        }

        private fun parseSlots(xml: String): List<DriveSlot> {
            val block = Regex("<mSlotsExp>(.*?)</mSlotsExp>", setOf(RegexOption.DOT_MATCHES_ALL))
                .find(xml)?.groupValues?.get(1) ?: return emptyList()
            val out = mutableListOf<DriveSlot>()
            val entryRegex = Regex("<n\\d+>(.*?)</n\\d+>", setOf(RegexOption.DOT_MATCHES_ALL))
            for (m in entryRegex.findAll(block)) {
                val body = m.groupValues[1]
                val slotNum = extractTag(body, "mSlotNumber").toIntOrNull() ?: out.size
                val statusRaw = extractTag(body, "mStatus").toIntOrNull() ?: 0
                val stateRaw = extractTag(body, "mDiskState").toIntOrNull() ?: 0
                val health = if ((statusRaw and 0x80) != 0) "empty" else when (stateRaw and 0x0F) {
                    0 -> "Good"
                    1 -> "Healed"
                    2 -> "Warning"
                    3 -> "Failed"
                    else -> "Unknown"
                }
                out += DriveSlot(
                    slot = slotNum,
                    health = health,
                    make = extractTag(body, "mMake"),
                    capacityBytes = extractTag(body, "mPhysicalCapacity").toLongOrNull() ?: 0L,
                    tempC = extractTag(body, "mTemperature"),
                    errors = extractTag(body, "mErrorCount").ifEmpty { "0" },
                )
            }
            return out
        }
    }
}

/** Choreographed 17-LED front-panel presets (matches `tools/drobo5n-leds/drobo5n_leds.py`). */
object LedShows {
    val presetNames = listOf("apeshit", "cylon", "vu-meter", "rainbow-wave", "disco", "breathe")

    private fun blueBar(count: Int): Int {
        val n = count.coerceIn(0, 10)
        return if (n == 0) 0 else ((1 shl n) - 1)
    }

    private fun blueComet(center: Int): Int {
        var m = 0
        for (i in (center - 1)..(center + 1)) {
            if (i in 0..9) m = m or (1 shl i)
        }
        return m
    }

    private fun vuBays(lvl: Int): List<LedColor> {
        val thresholds = listOf(9, 8, 6, 4, 2)
        val palette = listOf(LedColor.RED, LedColor.AMBER, LedColor.AMBER, LedColor.GREEN, LedColor.GREEN)
        return (0..4).map { i -> if (lvl >= thresholds[i]) palette[i] else LedColor.OFF }
    }

    fun framesFor(preset: String): List<LedFrame> = when (preset.lowercase()) {
        "cylon" -> {
            val path = (0..9).toList() + (8 downTo 1).toList()
            val bayCycle = listOf(LedColor.GREEN, LedColor.AMBER, LedColor.RED, LedColor.AMBER, LedColor.GREEN)
            path.mapIndexed { idx, pos ->
                val activeBay = pos / 2
                LedFrame(
                    blueMask = blueComet(pos),
                    bays = (0..4).map { b -> if (b == activeBay) bayCycle[b] else LedColor.OFF },
                    power = if (pos < 5) LedColor.GREEN else LedColor.AMBER,
                    activity = idx % 2 == 0,
                    brightness = 26,
                    label = "Cylon Comet",
                )
            }
        }
        "vu-meter" -> {
            val levels = listOf(2, 5, 8, 10, 9, 6, 3, 7, 10, 8, 5, 9, 10, 7, 4, 2)
            levels.map { lvl ->
                val pwr = when {
                    lvl >= 9 -> LedColor.RED
                    lvl >= 6 -> LedColor.AMBER
                    else -> LedColor.GREEN
                }
                LedFrame(blueBar(lvl), vuBays(lvl), pwr, lvl >= 7, 14 + (lvl * 17) / 10, label = "VU-Meter")
            }
        }
        "rainbow-wave" -> {
            val ring = listOf(LedColor.GREEN, LedColor.GREEN, LedColor.AMBER, LedColor.RED, LedColor.AMBER)
            val pwrs = listOf(LedColor.GREEN, LedColor.AMBER, LedColor.RED)
            (0 until 15).map { step ->
                var mask = 0
                for (k in 0..3) mask = mask or (1 shl ((step + k) % 10))
                LedFrame(mask, (0..4).map { b -> ring[(b + step) % ring.size] }, pwrs[step % 3], step % 3 == 0, 26, label = "Rainbow Wave")
            }
        }
        "disco" -> listOf(
            LedFrame(0x155, listOf(LedColor.GREEN, LedColor.AMBER, LedColor.RED, LedColor.AMBER, LedColor.GREEN), LedColor.GREEN, true, 29, 1.05, "Disco"),
            LedFrame(0x2AA, listOf(LedColor.RED, LedColor.GREEN, LedColor.AMBER, LedColor.GREEN, LedColor.RED), LedColor.AMBER, false, 24, 1.05, "Disco"),
            LedFrame(0x1B6, listOf(LedColor.AMBER, LedColor.RED, LedColor.GREEN, LedColor.RED, LedColor.AMBER), LedColor.RED, true, 30, 1.05, "Disco"),
            LedFrame(0x249, listOf(LedColor.GREEN, LedColor.RED, LedColor.AMBER, LedColor.GREEN, LedColor.AMBER), LedColor.AMBER, false, 25, 1.05, "Disco"),
            LedFrame(0x333, listOf(LedColor.RED, LedColor.AMBER, LedColor.GREEN, LedColor.AMBER, LedColor.RED), LedColor.GREEN, true, 31, 1.05, "Disco"),
            LedFrame(0x0CC, listOf(LedColor.AMBER, LedColor.GREEN, LedColor.RED, LedColor.GREEN, LedColor.AMBER), LedColor.RED, false, 22, 1.05, "Disco"),
        )
        "breathe" -> {
            val ramp = listOf(31, 26, 21, 16, 11, 6, 11, 16, 21, 26, 31)
            val p1 = listOf(LedColor.GREEN, LedColor.GREEN, LedColor.AMBER, LedColor.AMBER, LedColor.RED)
            val p2 = listOf(LedColor.RED, LedColor.AMBER, LedColor.GREEN, LedColor.AMBER, LedColor.RED)
            ramp.mapIndexed { idx, br ->
                LedFrame(0x3FF, if (idx < 6) p1 else p2, if (br >= 15) LedColor.GREEN else LedColor.AMBER, br >= 21, br, 1.2, "PWM Breathe")
            }
        }
        else -> {
            // Default: multi-act APESHIT show!
            framesFor("cylon").take(12) +
                framesFor("vu-meter").take(12) +
                framesFor("disco") +
                framesFor("rainbow-wave").take(10) +
                framesFor("breathe").take(8)
        }
    }
}
