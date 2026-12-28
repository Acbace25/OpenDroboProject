package org.opendrobo.dashboard

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    background = Color(0xFF0B0E14),
                    surface = Color(0xFF141923),
                    primary = Color(0xFF3B82F6),
                )
            ) {
                OpenDroboApp()
            }
        }
    }
}

private fun LedColor.toComposeColor(): Color = when (this) {
    LedColor.GREEN -> Color(0xFF22C55E)
    LedColor.AMBER -> Color(0xFFF59E0B)
    LedColor.RED -> Color(0xFFEF4444)
    LedColor.OFF -> Color(0xFF232833)
}

private data class FleetUnit(
    val name: String,
    val host: String,
    val modelHint: String,
    val lastStatus: String = "Tap to connect",
)

@Composable
fun OpenDroboApp() {
    val scope = rememberCoroutineScope()
    var tab by remember { mutableIntStateOf(0) }
    var host by remember { mutableStateOf("192.168.0.112") }
    var status by remember { mutableStateOf(DroboSession.demoStatus()) }
    var panel by remember { mutableStateOf(status.panel) }
    var bannerMsg by remember { mutableStateOf("Demo Mode loaded — enter your Drobo IP or open the Fleet tab!") }
    var speed by remember { mutableFloatStateOf(1.0f) }
    var brightness by remember { mutableFloatStateOf(26f) }
    var showJob by remember { mutableStateOf<Job?>(null) }
    var consoleInput by remember { mutableStateOf("showBattState") }
    var consoleOut by remember { mutableStateOf("OpenDrobo VxWorks LAN Console (CmdID 51) ready.") }
    var fleet by remember {
        mutableStateOf(
            listOf(
                FleetUnit("Drobo 5N (LAN)", "192.168.0.112", "Drobo 5N"),
                FleetUnit("Drobo 5N2 (LAN)", "192.168.0.113", "Drobo 5N2"),
                FleetUnit("Drobo B800fs (8-Bay)", "192.168.0.4", "Drobo B800fs"),
                FleetUnit("DroboShare", "192.168.0.3", "DroboShare"),
                FleetUnit("PC / 5D DAS Relay", "http://192.168.0.10:8085", "Drobo 5D via PC"),
            )
        )
    }
    var newFleetName by remember { mutableStateOf("") }
    var newFleetHost by remember { mutableStateOf("") }

    fun stopShow(restore: Boolean = true) {
        showJob?.cancel()
        showJob = null
        if (restore && !status.isDemo && status.cmd51Unlocked) {
            scope.launch(Dispatchers.IO) {
                runCatching {
                    DroboSession(status.host).use { s ->
                        s.connect()
                        s.restoreStockLeds(status.v2BaysUnlocked)
                    }
                }
            }
        }
    }

    DisposableEffect(Unit) {
        onDispose { showJob?.cancel() }
    }

    Scaffold(
        bottomBar = {
            NavigationBar(containerColor = Color(0xFF141923)) {
                listOf("Status", "17-LED Studio", "VxWorks", "Fleet").forEachIndexed { idx, label ->
                    NavigationBarItem(
                        selected = tab == idx,
                        onClick = { tab = idx },
                        icon = { Text(listOf("●", "✦", ">_", "☰")[idx], fontSize = 16.sp) },
                        label = { Text(label) },
                    )
                }
            }
        }
    ) { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(Color(0xFF0B0E14))
                .padding(pad)
                .padding(horizontal = 14.dp, vertical = 10.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // Header & Firmware Tier Badge
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("OpenDrobo Dashboard", fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Color.White)
                val tier = status.firmwareTier
                val tierColor = when (tier) {
                    FirmwareTier.VIRTUAL_OBR1 -> Color(0xFF06B6D4)
                    FirmwareTier.V3_HARDENED -> Color(0xFF10B981)
                    FirmwareTier.V2_FULL -> Color(0xFF22C55E)
                    FirmwareTier.V2_BAYS -> Color(0xFFA855F7)
                    FirmwareTier.V1 -> Color(0xFF38BDF8)
                    FirmwareTier.STOCK -> Color(0xFFF59E0B)
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(tierColor.copy(alpha = 0.18f))
                        .border(1.dp, tierColor, RoundedCornerShape(999.dp))
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                ) {
                    Text(
                        text = (if (tier.isCustom) "✓ " else "🔒 ") + tier.shortBadge,
                        color = tierColor,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                OutlinedTextField(
                    value = host,
                    onValueChange = { host = it },
                    label = { Text("Drobo IP or PC Relay (http://PC:8085)") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
                Button(onClick = {
                    stopShow(restore = false)
                    bannerMsg = "Connecting to $host..."
                    scope.launch {
                        val res = withContext(Dispatchers.IO) { runCatching { DroboSession.fetchStatus(host) } }
                        res.onSuccess { st ->
                            status = st
                            panel = st.panel
                            bannerMsg = if (st.isDemo) {
                                "Demo (${st.firmwareTier.label})"
                            } else {
                                "Connected to ${st.model} — ${st.firmwareTier.label}"
                            }
                        }.onFailure { err ->
                            bannerMsg = "Error: ${err.message}"
                        }
                    }
                }) { Text("Connect") }
            }

            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedButton(onClick = {
                    stopShow(restore = false)
                    host = "http://192.168.0.10:8085"
                    bannerMsg = "PC Relay Mode: enter your PC IP running `opendrobo_web.py --lan` to control USB/TB Drobo 5D/5D3/8D, DroboShare, or Virtual Drobo!"
                }) { Text("PC/5D Relay") }
                OutlinedButton(onClick = {
                    stopShow(restore = false)
                    status = DroboSession.demoStatus(FirmwareTier.VIRTUAL_OBR1, slotCount = 8)
                    panel = status.panel
                    bannerMsg = "Demo: 8-Bay Virtual Drobo B810n (OBR1 + DRStripe8 + Tier 1 PMU)"
                }) { Text("Virtual 8-Bay") }
                OutlinedButton(onClick = {
                    stopShow(restore = false)
                    status = DroboSession.demoStatus(FirmwareTier.V3_HARDENED, slotCount = 5)
                    panel = status.panel
                    bannerMsg = "Demo: ${status.firmwareTier.label}"
                }) { Text("ODP-CF 5N") }
                OutlinedButton(onClick = {
                    stopShow(restore = false)
                    status = DroboSession.demoStatus(FirmwareTier.STOCK, slotCount = 5)
                    panel = status.panel
                    bannerMsg = "Demo: Stock Official FW (custom LEDs & console locked)"
                }) { Text("Demo Stock") }
                OutlinedButton(onClick = {
                    scope.launch(Dispatchers.IO) {
                        if (!status.isDemo) {
                            runCatching {
                                DroboSession(status.host).use { s ->
                                    s.connect()
                                    s.sendTmCmd(26, "<Params><IdentifyInterval>10</IdentifyInterval></Params>")
                                }
                            }
                        }
                    }
                    bannerMsg = "Blinking Identify LEDs (10s)..."
                }) { Text("Blink") }
                OutlinedButton(onClick = {
                    scope.launch(Dispatchers.IO) {
                        if (!status.isDemo) {
                            runCatching {
                                DroboSession(status.host).use { s ->
                                    s.connect()
                                    s.sendTmCmd(76)
                                }
                            }
                        }
                    }
                    bannerMsg = "Toggled Night Mode"
                }) { Text("Night") }
                OutlinedButton(onClick = {
                    scope.launch(Dispatchers.IO) {
                        if (!status.isDemo) {
                            runCatching {
                                DroboSession(status.host).use { s ->
                                    s.connect()
                                    s.syncTime()
                                }
                            }
                        }
                    }
                    bannerMsg = "Synced Drobo clock to phone time (CmdID 82)"
                }) { Text("Sync Clock") }
            }

            Text(bannerMsg, color = Color(0xFF93C5FD), fontSize = 13.sp)

            if (status.isPulledBadFirmware) {
                Card(
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF7F1D1D)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        "⛔ WARNING: Pulled/bad Drobo firmware (${status.firmware}) detected! Drobo pulled 4.3.0 & 4.3.1 after verified bugs — downgrade to known-good 4.2.1!",
                        color = Color(0xFFFEE2E2),
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }

            // Interactive Drobo 5N Front-Panel Visual (strictly gated by detected firmware tier!)
            FrontPanelCard(
                frame = panel,
                onCycleBay = { idx ->
                    if (!status.v2BaysUnlocked) {
                        bannerMsg = "🔒 Drive Bay LED control requires Custom FW v2 (detected: ${status.firmwareTier.shortBadge})"
                    } else {
                        val next = panel.bays.toMutableList()
                        next[idx] = next[idx].next()
                        panel = panel.copy(bays = next, label = "Custom Paint")
                    }
                },
                onToggleBlue = { idx ->
                    if (!status.cmd51Unlocked) {
                        bannerMsg = "🔒 Blue LED painting requires Custom FW v1 or v2 (locked on Stock FW)"
                    } else {
                        panel = panel.copy(blueMask = panel.blueMask xor (1 shl idx), label = "Custom Paint")
                    }
                },
                onCyclePower = {
                    if (!status.cmd51Unlocked) {
                        bannerMsg = "🔒 Power LED override requires Custom FW v1 or v2 (locked on Stock FW)"
                    } else {
                        panel = panel.copy(power = panel.power.next(), label = "Custom Paint")
                    }
                },
                onToggleActivity = {
                    if (!status.v2ActivityUnlocked) {
                        bannerMsg = "🔒 Activity LED (⇌) requires Custom FW v2 Full (hex14)"
                    } else {
                        panel = panel.copy(activity = !panel.activity, label = "Custom Paint")
                    }
                },
            )

            when (tab) {
                0 -> StatusSection(status)
                1 -> StudioSection(
                    status = status,
                    speed = speed,
                    onSpeedChange = { speed = it },
                    brightness = brightness,
                    onBrightnessChange = { brightness = it },
                    isRunning = showJob != null,
                    onStartPreset = { preset ->
                        if (!status.cmd51Unlocked) {
                            bannerMsg = "🔒 17-LED Light Shows require OpenDrobo Custom FW v1 or v2 (blocked on Stock FW)."
                            return@StudioSection
                        }
                        stopShow(restore = false)
                        val frames = LedShows.framesFor(preset)
                        val spd = speed.toDouble().coerceIn(0.25, 5.0)
                        val allowFast = spd > 2.0
                        val minMs = if (allowFast) 20L else 80L
                        val baseMs = maxOf(minMs, (160.0 / spd).toLong())
                        bannerMsg = "Running '$preset' at ${"%.2f".format(spd)}x..."
                        showJob = scope.launch(Dispatchers.IO) {
                            var session: DroboSession? = null
                            try {
                                if (!status.isDemo) {
                                    session = DroboSession(status.host).also { it.connect() }
                                }
                                var lastBay: Int? = null
                                var lastBlue: Int? = null
                                var lastPwr: LedColor? = null
                                var lastLvl: Int? = null
                                while (isActive) {
                                    for (fr in frames) {
                                        if (!isActive) break
                                        val t0 = System.currentTimeMillis()
                                        withContext(Dispatchers.Main) { panel = fr }
                                        if (session != null) {
                                            if (status.v2BaysUnlocked) {
                                                val bm = DroboSession.encodeBayMask(
                                                    fr.bays,
                                                    if (status.v2ActivityUnlocked) fr.activity else null,
                                                )
                                                if (bm != lastBay) {
                                                    session.sendEsaCommand("ledtest bays ${bm.toString(16)}")
                                                    lastBay = bm
                                                }
                                            }
                                            if (fr.blueMask != lastBlue) {
                                                session.sendEsaCommand("ledseq capacity default ${fr.blueMask.toString(16)}")
                                                lastBlue = fr.blueMask
                                            }
                                            if (fr.power != lastPwr) {
                                                session.sendEsaCommand("ledtest power ${fr.power.cliName}")
                                                lastPwr = fr.power
                                            }
                                            val lvl = DroboSession.pmuToEsaLevel(fr.brightness)
                                            if (lvl != lastLvl) {
                                                session.sendEsaCommand("ledLevel $lvl")
                                                lastLvl = lvl
                                            }
                                        }
                                        val waitMs = maxOf(minMs, (baseMs * fr.delayScale).toLong()) - (System.currentTimeMillis() - t0)
                                        if (waitMs > 0) delay(waitMs)
                                    }
                                }
                            } catch (e: Exception) {
                                withContext(Dispatchers.Main) { bannerMsg = "Show stopped: ${e.message}" }
                            } finally {
                                session?.let { s ->
                                    runCatching { s.restoreStockLeds(status.v2BaysUnlocked) }
                                    s.close()
                                }
                            }
                        }
                    },
                    onApplyPaint = {
                        if (!status.cmd51Unlocked) {
                            bannerMsg = "🔒 Custom LED painting requires OpenDrobo Custom FW v1 or v2."
                            return@StudioSection
                        }
                        stopShow(restore = false)
                        val cur = panel
                        val br = brightness.toInt()
                        scope.launch(Dispatchers.IO) {
                            if (!status.isDemo) {
                                runCatching {
                                    DroboSession(status.host).use { s ->
                                        s.connect()
                                        if (status.v2BaysUnlocked) {
                                            val bm = DroboSession.encodeBayMask(
                                                cur.bays,
                                                if (status.v2ActivityUnlocked) cur.activity else null,
                                            )
                                            s.sendEsaCommand("ledtest bays ${bm.toString(16)}")
                                        }
                                        s.sendEsaCommand("ledseq capacity default ${cur.blueMask.toString(16)}")
                                        s.sendEsaCommand("ledtest power ${cur.power.cliName}")
                                        s.sendEsaCommand("ledLevel ${DroboSession.pmuToEsaLevel(br)}")
                                    }
                                }
                            }
                        }
                        bannerMsg = "Applied custom painted LEDs!"
                    },
                    onStopRestore = {
                        stopShow(restore = true)
                        bannerMsg = "Stopped show & restored stock LEDs."
                    },
                )
                2 -> ConsoleSection(
                    status = status,
                    input = consoleInput,
                    onInputChange = { consoleInput = it },
                    output = consoleOut,
                    onRun = { cmd ->
                        if (!status.cmd51Unlocked) {
                            consoleOut = "LOCKED: VxWorks Console (CmdID 51) is blocked on Stock Official Firmware — flash Custom FW v1 or v2!"
                            return@ConsoleSection
                        }
                        consoleInput = cmd
                        consoleOut = "> $cmd\nRunning..."
                        scope.launch {
                            val reply = withContext(Dispatchers.IO) {
                                if (status.isDemo) {
                                    "[Demo] Simulated reply for `$cmd` — connect to a live v1/v2 Drobo 5N!"
                                } else {
                                    runCatching {
                                        DroboSession(status.host).use { s ->
                                            s.connect()
                                            s.sendEsaCommand(cmd)
                                        }
                                    }.getOrElse { "ERROR: ${it.message}" }
                                }
                            }
                            consoleOut = "> $cmd\n$reply"
                        }
                    },
                )
                3 -> FleetSection(
                    fleet = fleet,
                    activeHost = status.host,
                    newName = newFleetName,
                    newHost = newFleetHost,
                    onNewNameChange = { newFleetName = it },
                    onNewHostChange = { newFleetHost = it },
                    onAddUnit = {
                        val h = newFleetHost.trim()
                        if (h.isNotEmpty()) {
                            val n = newFleetName.trim().ifEmpty { h }
                            fleet = fleet + FleetUnit(n, h, "Custom Unit")
                            newFleetName = ""
                            newFleetHost = ""
                            bannerMsg = "Added $n ($h) to Fleet!"
                        }
                    },
                    onRemoveUnit = { targetHost ->
                        fleet = fleet.filterNot { it.host == targetHost }
                    },
                    onSelectUnit = { unit ->
                        stopShow(restore = false)
                        host = unit.host
                        tab = 0
                        bannerMsg = "Switching to ${unit.name} (${unit.host})..."
                        scope.launch {
                            val res = withContext(Dispatchers.IO) { runCatching { DroboSession.fetchStatus(unit.host) } }
                            res.onSuccess { st ->
                                status = st
                                panel = st.panel
                                bannerMsg = "Connected to ${st.model} (${unit.host}) — ${st.firmwareTier.label}"
                                fleet = fleet.map {
                                    if (it.host == unit.host) it.copy(lastStatus = "Online: ${st.model} (${st.firmware})") else it
                                }
                            }.onFailure { err ->
                                bannerMsg = "Fleet connect error (${unit.host}): ${err.message}"
                                fleet = fleet.map {
                                    if (it.host == unit.host) it.copy(lastStatus = "Offline: ${err.message?.take(36)}") else it
                                }
                            }
                        }
                    },
                    onProbeAll = {
                        bannerMsg = "Probing all ${fleet.size} saved Fleet units..."
                        scope.launch {
                            val updated = withContext(Dispatchers.IO) {
                                fleet.map { u ->
                                    val r = runCatching { DroboSession.fetchStatus(u.host) }
                                    r.fold(
                                        onSuccess = { st -> u.copy(lastStatus = "Online: ${st.model} (${st.firmware})") },
                                        onFailure = { err -> u.copy(lastStatus = "Offline (${err.message?.take(28) ?: "unreachable"})") },
                                    )
                                }
                            }
                            fleet = updated
                            val online = updated.count { it.lastStatus.startsWith("Online") }
                            bannerMsg = "Fleet probe complete: $online / ${updated.size} units online."
                        }
                    },
                )
            }

            Text(
                "OpenDroboProject (GPL-3.0) — Provided AS-IS with NO WARRANTY or liability. Trusted private LAN only.",
                color = Color(0xFF64748B),
                fontSize = 11.sp,
            )
        }
    }
}

@Composable
private fun FrontPanelCard(
    frame: LedFrame,
    onCycleBay: (Int) -> Unit,
    onToggleBlue: (Int) -> Unit,
    onCyclePower: () -> Unit,
    onToggleActivity: () -> Unit,
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Color(0xFF141923)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                "drobo  •  ${frame.label.ifEmpty { "Tap LEDs to Paint" }}",
                color = Color(0xFFCBD5E1),
                fontWeight = FontWeight.Bold,
                fontSize = 14.sp,
            )
            Spacer(Modifier.height(10.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(Color(0xFF0A0D12))
                    .border(1.dp, Color(0xFF273144), RoundedCornerShape(14.dp))
                    .padding(14.dp),
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    // Dynamic 4 / 5 / 8 / 12 Vertical Drive Bays on right
                    val bayCount = maxOf(4, frame.bays.size)
                    val bayHeight = if (bayCount >= 8) 14.dp else 22.dp
                    val bayGap = if (bayCount >= 8) 5.dp else 8.dp
                    Column(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalAlignment = Alignment.End,
                        verticalArrangement = Arrangement.spacedBy(bayGap),
                    ) {
                        for (i in 0 until bayCount) {
                            Box(
                                modifier = Modifier
                                    .width(12.dp)
                                    .height(bayHeight)
                                    .clip(RoundedCornerShape(4.dp))
                                    .background(frame.bays.getOrElse(i) { LedColor.OFF }.toComposeColor())
                                    .clickable { onCycleBay(i) },
                            )
                        }
                    }
                    Spacer(Modifier.height(14.dp))
                    // Bottom strip: Power + 10 Blue LEDs + Activity (⇌)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            modifier = Modifier
                                .size(13.dp)
                                .clip(CircleShape)
                                .background(frame.power.toComposeColor())
                                .clickable { onCyclePower() },
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            for (i in 0..9) {
                                val lit = ((frame.blueMask shr i) and 1) == 1
                                Box(
                                    modifier = Modifier
                                        .size(10.dp)
                                        .clip(CircleShape)
                                        .background(if (lit) Color(0xFF38BDF8) else Color(0xFF1E293B))
                                        .clickable { onToggleBlue(i) },
                                )
                            }
                        }
                        Box(
                            modifier = Modifier
                                .size(11.dp)
                                .clip(CircleShape)
                                .background(if (frame.activity) Color(0xFFA3E635) else Color(0xFF1E293B))
                                .clickable { onToggleActivity() },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun StatusSection(status: DroboStatus) {
    val tier = status.firmwareTier
    Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF141923)), modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("System Vitals & Detected Firmware", fontWeight = FontWeight.Bold, color = Color.White)
            Text("Model: ${status.model} (${status.name})", color = Color(0xFFCBD5E1), fontSize = 13.sp)
            Text("Serial: ${status.serial.ifEmpty { "—" }}  |  FW: ${status.firmware}", color = Color(0xFFCBD5E1), fontSize = 13.sp)
            Text(
                "Detected Tier: ${tier.label}",
                color = if (tier.isCustom) Color(0xFF86EFAC) else Color(0xFFFCD34D),
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Text("Uptime: ${status.uptime}", color = Color(0xFFCBD5E1), fontSize = 13.sp)
            if (status.cmd51Unlocked) {
                val battColor = if ((status.batteryMv ?: 4000) < 500) Color(0xFFF87171) else Color(0xFF86EFAC)
                Text(
                    "Power: AC ${status.acMv?.let { "${it}mV" } ?: "—"}  |  Battery ${status.batteryMv?.let { "${it}mV" } ?: "—"}",
                    color = battColor,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    "Temps: CPU ${status.cpuTempC ?: "—"}°C  |  PMU ${status.pmuTempC ?: "—"}°C  |  Fan ${status.fanSpeed ?: "—"}",
                    color = Color(0xFFCBD5E1),
                    fontSize = 13.sp,
                )
            } else {
                Text(
                    "🔒 Battery & PMU Telemetry locked on Stock Official FW (flash OpenDrobo ODP-CF firmware to unlock).",
                    color = Color(0xFFFCD34D),
                    fontSize = 12.sp,
                )
            }
            Text(
                "Features: Cmd51=${if (status.cmd51Unlocked) "✓" else "🔒"} | ${status.slotCount}-Bay=${if (status.v2BaysUnlocked) "✓" else "🔒"} | Act⇌=${if (status.v2ActivityUnlocked) "✓" else "🔒"} | ODP-CF=${if (status.v3Hardened) "✓" else "🔒"} | SSH=${if (status.sshOpen) "✓" else "🔒"}",
                color = Color(0xFF93C5FD),
                fontSize = 12.sp,
            )
            Spacer(Modifier.height(6.dp))
            Text("Drive Bays", fontWeight = FontWeight.Bold, color = Color.White)
            if (status.slots.isEmpty()) {
                Text("No drives inserted (diskless).", color = Color(0xFF94A3B8), fontSize = 13.sp)
            } else {
                status.slots.forEach { sl ->
                    val gb = if (sl.capacityBytes > 0) "${"%.1f".format(sl.capacityBytes / 1e9)} GB" else "—"
                    Text(
                        "Bay ${sl.slot + 1}: ${sl.health}  ${sl.make.ifEmpty { "(empty)" }}  $gb",
                        color = Color(0xFFCBD5E1),
                        fontSize = 13.sp,
                    )
                }
            }
        }
    }
}

@Composable
private fun StudioSection(
    status: DroboStatus,
    speed: Float,
    onSpeedChange: (Float) -> Unit,
    brightness: Float,
    onBrightnessChange: (Float) -> Unit,
    isRunning: Boolean,
    onStartPreset: (String) -> Unit,
    onApplyPaint: () -> Unit,
    onStopRestore: () -> Unit,
) {
    val unlocked = status.cmd51Unlocked
    Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF141923)), modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(
                if (unlocked) "17-LED Light Show Studio" else "🔒 17-LED Studio (Locked on Stock FW)",
                fontWeight = FontWeight.Bold,
                color = if (unlocked) Color.White else Color(0xFFFCD34D),
            )
            if (!unlocked) {
                Text(
                    "Stock Official Firmware blocks VxWorks CmdID 51. Blink, Night Mode, and Sync Clock in the top bar still work! Flash OpenDrobo ODP-CF firmware to unlock all LEDs.",
                    color = Color(0xFFFDE68A),
                    fontSize = 12.sp,
                )
            } else if (!status.v2BaysUnlocked) {
                Text(
                    "Custom FW v1 detected: 10 Blue LEDs, Power & PWM work. Upgrade to Custom FW v2 to also animate all 5 Drive Bays + Activity LED (⇌).",
                    color = Color(0xFF93C5FD),
                    fontSize = 12.sp,
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = { onStartPreset("apeshit") },
                    enabled = unlocked,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFF59E0B), contentColor = Color.Black),
                ) { Text("APESHIT SHOW", fontWeight = FontWeight.ExtraBold) }
                Button(
                    onClick = onStopRestore,
                    enabled = unlocked,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF991B1B)),
                ) { Text(if (isRunning) "Stop & Restore" else "Restore LEDs") }
            }
            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                LedShows.presetNames.filter { it != "apeshit" }.forEach { preset ->
                    OutlinedButton(onClick = { onStartPreset(preset) }, enabled = unlocked) { Text(preset) }
                }
            }
            Text("Speed: ${"%.2f".format(speed)}x (up to 5.0x Turbo)", color = Color(0xFFCBD5E1), fontSize = 13.sp)
            Slider(value = speed, onValueChange = onSpeedChange, valueRange = 0.25f..5.0f, enabled = unlocked)
            Text("Brightness: ${brightness.toInt()}/31", color = Color(0xFFCBD5E1), fontSize = 13.sp)
            Slider(value = brightness, onValueChange = onBrightnessChange, valueRange = 1f..31f, enabled = unlocked)
            Button(onClick = onApplyPaint, enabled = unlocked, modifier = Modifier.fillMaxWidth()) {
                Text("Apply Painted Front-Panel LEDs")
            }
        }
    }
}

@Composable
private fun ConsoleSection(
    status: DroboStatus,
    input: String,
    onInputChange: (String) -> Unit,
    output: String,
    onRun: (String) -> Unit,
) {
    val unlocked = status.cmd51Unlocked
    Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF141923)), modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                if (unlocked) "VxWorks Console (CmdID 51)" else "🔒 VxWorks Console (Locked on Stock FW)",
                fontWeight = FontWeight.Bold,
                color = if (unlocked) Color.White else Color(0xFFFCD34D),
            )
            if (!unlocked) {
                Text(
                    "Stock Official Firmware blocks CmdID 51 (eCmdRunESACommand). Flash OpenDrobo ODP-CF firmware to unlock VxWorks console commands.",
                    color = Color(0xFFFDE68A),
                    fontSize = 12.sp,
                )
            }
            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                listOf("showBattState", "showPMUTemps", "batVoltHistory", "listSlots", "SmartStatus", "ledman", "version", "help")
                    .forEach { cmd -> OutlinedButton(onClick = { onRun(cmd) }, enabled = unlocked) { Text(cmd) } }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = input,
                    onValueChange = onInputChange,
                    label = { Text("Command") },
                    singleLine = true,
                    enabled = unlocked,
                    modifier = Modifier.weight(1f),
                )
                Button(onClick = { onRun(input.trim()) }, enabled = unlocked) { Text("Run") }
            }
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(Color(0xFF070A0F))
                    .border(1.dp, Color(0xFF273144), RoundedCornerShape(8.dp))
                    .padding(10.dp),
            ) {
                Text(output, color = Color(0xFFA7F3D0), fontFamily = FontFamily.Monospace, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun FleetSection(
    fleet: List<FleetUnit>,
    activeHost: String,
    newName: String,
    newHost: String,
    onNewNameChange: (String) -> Unit,
    onNewHostChange: (String) -> Unit,
    onAddUnit: () -> Unit,
    onRemoveUnit: (String) -> Unit,
    onSelectUnit: (FleetUnit) -> Unit,
    onProbeAll: () -> Unit,
) {
    Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF141923)), modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Drobo Fleet Switcher (v2.4)", fontWeight = FontWeight.Bold, color = Color.White, fontSize = 15.sp)
                OutlinedButton(onClick = onProbeAll) { Text("Probe All") }
            }
            Text(
                "Tap any saved Drobo NAS, B800fs, DroboShare, Virtual Drobo, or PC/5D Relay to switch instantly.",
                color = Color(0xFF94A3B8),
                fontSize = 12.sp,
            )
            fleet.forEach { unit ->
                val isActive = unit.host == activeHost
                val isOnline = unit.lastStatus.startsWith("Online")
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(if (isActive) Color(0xFF1E293B) else Color(0xFF0F141E))
                        .border(
                            1.dp,
                            if (isActive) Color(0xFF3B82F6) else Color(0xFF273144),
                            RoundedCornerShape(10.dp),
                        )
                        .clickable { onSelectUnit(unit) }
                        .padding(10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(unit.name, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                        Text("${unit.host}  •  ${unit.modelHint}", color = Color(0xFF94A3B8), fontSize = 11.sp)
                        Text(
                            unit.lastStatus,
                            color = if (isOnline) Color(0xFF22C55E) else Color(0xFFF59E0B),
                            fontSize = 11.sp,
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Button(onClick = { onSelectUnit(unit) }) { Text("Open") }
                        OutlinedButton(onClick = { onRemoveUnit(unit.host) }) { Text("×") }
                    }
                }
            }
            Text("Add Unit to Fleet", fontWeight = FontWeight.Bold, color = Color.White, fontSize = 13.sp)
            OutlinedTextField(
                value = newName,
                onValueChange = onNewNameChange,
                label = { Text("Label (e.g. Lab B800fs)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = newHost,
                    onValueChange = onNewHostChange,
                    label = { Text("IP or http://PC:8085") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
                Button(onClick = onAddUnit) { Text("Add") }
            }
        }
    }
}
