package org.zhixu.app.domain

import org.junit.Assert.*
import org.junit.Test

class ContractTest {
    @Test fun decodesSharedV1Fixtures() {
        val record = Contract.decode<Record>(fixture("record.note.json"))
        val derivation = Contract.decode<Derivation>(fixture("derivation.summary.json"))
        val confirmation = Contract.decode<Confirmation>(fixture("confirmation.summary.json"))

        assertEquals("Asia/Shanghai", record.sourceTimezone)
        assertEquals(0L, record.revision)
        assertEquals(record.recordId, derivation.evidence.single().recordId)
        assertEquals(derivation.result, confirmation.snapshot)
        assertEquals(confirmation, Contract.decode<Confirmation>(Contract.encode(confirmation)))
    }

    @Test fun unsupportedVersionRetainsOriginalPayload() {
        val payload = fixture("record.note.json").replace("\"schema_version\": 1", "\"schema_version\": 2")
        val error = assertThrows(UnsupportedSchema::class.java) { Contract.decode<Record>(payload) }
        assertEquals(payload, error.original)
    }

    @Test fun missingDerivationIdentityIsRejectedRatherThanGeneratedOnDecode() {
        val payload = fixture("derivation.summary.json").lineSequence()
            .filterNot { "\"derivation_id\"" in it }.joinToString("\n")
        assertThrows(kotlinx.serialization.SerializationException::class.java) { Contract.decode<Derivation>(payload) }
    }

    private fun fixture(name: String): String =
        requireNotNull(javaClass.classLoader?.getResource(name)).readText()
}
