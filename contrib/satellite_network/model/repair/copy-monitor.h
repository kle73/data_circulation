#ifndef COPY_MONITOR_H
#define COPY_MONITOR_H

#include "../strategy-interfaces.h"

#include "ns3/packet.h"
#include "ns3/ptr.h"

#include <cstdint>
#include <string>
#include <unordered_set>

namespace ns3
{

class CopyRepair;
class SatelliteForwardingApp;
class SatPacketHeader;

/**
 * Accounting of the stored copies for the loss and decay runs (one per
 * satellite; created with --copyStats, --traceEvery > 0 or --copyRepair).
 * It only observes the store: the simulation runs exactly as without it.
 *
 * Counts (cumulative, per satellite), written every second to
 * repair/copy_statsS<run>.csv:
 *   inserted          copies of new objects stored by this satellite (their origin)
 *   second            missing second copies created by this satellite (fill period)
 *   reinserted        lost copies written again by this satellite (CopyRepair)
 *   lost              stored copies lost on the ISLs into this satellite (--linkLossRate)
 *   dropped           stored copies dropped at this satellite (full queue)
 *   deleted           copies of this satellite deleted by it (expired, or outdated after a repair)
 *   detected          copies of this satellite found lost (CopyRepair)
 *   false_detected    of them copies that passed later after all
 *   false_reinserted  outdated copies deleted because their repair was already written
 *   tracked, waiting_up, waiting_down, lap_up, lap_down
 *                     state of the repair (fragments watched, repairs waiting for room,
 *                     lap estimates [s]); 0 without repair
 * Summed over all satellites, inserted + second + reinserted - lost - dropped
 * - deleted is the number of stored copies.
 *
 * Traced objects (every traceEvery-th object of every origin, by object id):
 * every event of their copies is written to repair/copy_eventsS<run>.csv:
 *   time, node (where it happened), event, origin, id (packet id of the
 *   fragment at its origin, shared by both copies), object, fragment,
 *   direction (0 UP, 1 DOWN), generation (0: original, n: n-th repair).
 * Events: insert, second, reinsert, lost, dropped, expired, outdated, detect,
 * false_detect, and with traceSeen the first pass of a fragment (any copy) at
 * every satellite (seen).
 */
class CopyMonitor
{
  public:
    struct Config
    {
        uint32_t traceEvery{0}; ///< trace every traceEvery-th object of every origin (0: none)
        bool traceSeen{false};  ///< log the first pass of every traced fragment at every satellite
    };

    CopyMonitor(SatelliteForwardingApp* app, const Config& config);
    ~CopyMonitor();

    /// The repair of this satellite (for the statistics), nullptr if none.
    void SetRepair(const CopyRepair* repair) { m_repair = repair; }
    /// Creates the output files (once) and starts the statistics.
    void Start();
    /// Writes the buffered events.
    void Flush();

    /// True if the object is traced.
    bool IsTraced(uint16_t origin, uint32_t objectId) const;

    // ── Copies of this satellite (it is their origin) ────────────────────────
    void OnInserted(const SatPacketHeader& header);
    void OnReinserted(const SatPacketHeader& header, uint32_t generation);
    /// reason: "expired" | "outdated" (an older generation than the one its origin wrote last)
    void OnDeleted(const SatPacketHeader& header, const char* reason, uint32_t generation = 0);
    void OnDetected(const SatPacketHeader& header, uint32_t generation);
    void OnFalseDetection(const SatPacketHeader& header, uint32_t generation);

    // ── Copies of any origin ─────────────────────────────────────────────────
    void OnSecondCopy(const SatPacketHeader& header);
    /// A packet (header in front) lost on its ISL hop into this satellite.
    void OnLost(Ptr<const Packet> packet);
    /// A packet (header in front) dropped at this satellite.
    void OnDropped(Ptr<const Packet> packet);
    /// Every packet this satellite receives (header in front).
    void OnReceive(Ptr<const Packet> packet);

    /// Generation of a stored copy (RepairGenerationTag, 0 without).
    static uint32_t GetGeneration(Ptr<const Packet> packet);

  private:
    void WriteStatistics();
    void Event(const char* event, const SatPacketHeader& header, uint32_t generation);
    /// Header of a stored copy (UP or DOWN) in front of `packet`; false for other packets.
    static bool PeekStoredCopy(Ptr<const Packet> packet, SatPacketHeader& header);


    SatelliteForwardingApp* m_app;
    Config m_config;
    const CopyRepair* m_repair{nullptr};
    std::string m_statsFile;
    std::string m_eventsFile;
    std::string m_buffer; ///< events not yet written
    std::unordered_set<uint64_t> m_seen; ///< traced fragments seen here (origin << 32 | id)

    uint64_t m_inserted{0};
    uint64_t m_second{0};
    uint64_t m_reinserted{0};
    uint64_t m_lost{0};
    uint64_t m_dropped{0};
    uint64_t m_deleted{0};
    uint64_t m_detected{0};
    uint64_t m_falseDetected{0};
    uint64_t m_falseReinserted{0};
};

} // namespace ns3

#endif // COPY_MONITOR_H
