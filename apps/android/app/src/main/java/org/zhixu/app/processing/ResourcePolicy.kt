package org.zhixu.app.processing

data class ResourceSnapshot(
    val recording: Boolean = false,
    val thermalStatus: Int = 0,
    val lowMemory: Boolean = false,
    val batteryPercent: Int? = null,
    val charging: Boolean = false,
    val availableBytes: Long? = null,
)

enum class ResourceBlock { RECORDING, THERMAL, MEMORY, BATTERY, SPACE }

class ResourcePolicy(
    private val minimumBattery: Int = 15,
    private val minimumFreeBytes: Long = 128L * 1024 * 1024,
) {
    fun block(value: ResourceSnapshot): ResourceBlock? = when {
        value.recording -> ResourceBlock.RECORDING
        value.thermalStatus >= 3 -> ResourceBlock.THERMAL
        value.lowMemory -> ResourceBlock.MEMORY
        !value.charging && value.batteryPercent?.let { it < minimumBattery } == true -> ResourceBlock.BATTERY
        value.availableBytes?.let { it < minimumFreeBytes } == true -> ResourceBlock.SPACE
        else -> null
    }
}
