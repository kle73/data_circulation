#ifndef COPY_REPAIR_H
#define COPY_REPAIR_H

#include "../strategy-interfaces.h"

#include "ns3/packet.h"
#include "ns3/tag.h"

#include <cstdint>
#include <deque>
#include <string>
#include <unordered_map>

namespace ns3
{

class CopyMonitor;
class SatelliteForwardingApp;
class SatPacketHeader;

/**
 * Generation of a stored copy: 0 for the original (no tag), n for the n-th
 * time its origin wrote it again (CopyRepair). A packet tag, so it does not
 * change the size of the packets.
 */
class RepairGenerationTag : public Tag
{
  public:
    static TypeId GetTypeId();
    TypeId GetInstanceTypeId() const override;
    uint32_t GetSerializedSize() const override;
    void Serialize(TagBuffer buffer) const override;
    void Deserialize(TagBuffer buffer) override;
    void Print(std::ostream& os) const override;

    void SetGeneration(uint32_t generation) { m_generation = generation; }
    uint32_t GetGeneration() const { return m_generation; }

  private:
    uint32_t m_generation{0};
};

/**
 * Repair of lost copies by their origin, without feedback (one per satellite,
 * --copyRepair=monitor | reinsert).
 *
 * The origin of an object keeps it while it lives (until its time to live
 * expires) and watches its own copies pass: every stored copy passes its
 * origin at least once per lap of its ring. A copy that has not passed for
 * timeoutLaps laps is taken as lost, plus switchLaps laps if a switch of its
 * ring started in that time (the copy may miss one visit while its ring
 * relocates).
 *
 *  - monitor: lost copies are only counted (CopyMonitor: detected, and
 *    false_detected if the copy passes later after all).
 *  - reinsert: the origin writes a lost copy again, with the same packet id
 *    and the next generation (RepairGenerationTag), into the room the loss
 *    left: the gap in the stream that the storage queue of the origin would
 *    otherwise fill with a dummy (SatelliteForwardingApp::RegulateStorageQueue
 *    calls Reinsert before it tops the queue up), or, while the queue is
 *    still filling, room below its fill level. The storage level does not
 *    change: it still counts the lost copy. Nothing is written while the
 *    direction is paused around a switch (SatelliteForwardingApp::
 *    IsInsertionPaused) or blocked. If the original copy passes the
 *    origin after all, it was not lost: a repair still waiting is cancelled,
 *    and if the repair has already been written the outdated copy is deleted.
 *
 * Lap: the larger of an a-priori estimate (number of satellites times the
 * in-plane propagation delay plus the queueing delay of a full storage queue)
 * and the longest time between two passes of an own copy measured within the
 * last 30 to 60 s (gaps across a switch of the copy's ring excluded).
 */
class CopyRepair
{
  public:
    enum class Mode
    {
        MONITOR,
        REINSERT,
    };

    struct Config
    {
        Mode mode{Mode::MONITOR};
        double timeoutLaps{1.25}; ///< a copy is lost after this many laps without a pass (>= 1)
        double switchLaps{1.0};   ///< extra laps if a switch of its ring started in that time
    };

    /// "monitor" | "reinsert"
    static Mode ParseMode(const std::string& mode);

    CopyRepair(SatelliteForwardingApp* app, CopyMonitor* monitor, const Config& config);

    /// Computes the a-priori lap and starts the periodic check.
    void Start();

    /// A new copy of this satellite enters its storage queue.
    void OnInserted(const SatPacketHeader& header);
    /// A copy of this satellite (not expired) passes it, `packet` without its
    /// header. Returns false if the copy is outdated and must be deleted.
    bool OnPass(Ptr<const Packet> packet, const SatPacketHeader& header);
    /// A copy of this satellite has been deleted or replaced (expired).
    void Forget(const SatPacketHeader& header);
    /// Writes up to `room` waiting repairs of `direction` into its storage
    /// queue; returns the number written.
    uint64_t Reinsert(direction_t direction, uint64_t room);

    // ── State (statistics) ───────────────────────────────────────────────────
    uint64_t GetNumTracked() const { return m_fragments.size(); }
    uint64_t GetNumWaiting(direction_t direction) const;
    /// Current lap estimate of the copies of `direction` [s].
    double GetLap(direction_t direction) const;

  private:
    /// One copy (UP or DOWN) of an own fragment.
    struct Copy
    {
        double lastSeen{0.0};    ///< insertion, last pass or repair [s]
        uint32_t generation{0};  ///< current generation
        bool expected{false};    ///< the copy exists (inserted here or seen passing)
        bool lost{false};        ///< found lost (monitor) or repair waiting (reinsert)
    };

    /// An own fragment (both copies share its packet id).
    struct Fragment
    {
        uint32_t objectId{0};
        uint32_t fragmentId{0};
        uint64_t creationTimeMs{0};
        uint64_t ttlS{0};
        Copy copies[2]; ///< UP, DOWN
    };

    /// Longest pass interval within the last two windows.
    struct FadingMax
    {
        double current{0.0};
        double previous{0.0};
        double Get() const { return current > previous ? current : previous; }
    };

    void Check();
    /// Writes the repairs that fit into a storage queue that is still filling.
    void ReinsertWhileFilling();
    /// Header of fragment `id` for a copy of `direction`.
    void MakeHeader(uint32_t id, const Fragment& fragment, direction_t direction, SatPacketHeader& header) const;
    bool IsExpired(const Fragment& fragment) const;

    SatelliteForwardingApp* m_app;
    CopyMonitor* m_monitor;
    Config m_config;
    double m_aprioriLap{0.0};
    FadingMax m_lap[2];
    double m_windowStart{0.0};
    std::unordered_map<uint32_t, Fragment> m_fragments; ///< by packet id
    std::deque<uint32_t> m_waiting[2]; ///< packet ids of the repairs waiting for room, UP and DOWN
};

} // namespace ns3

#endif // COPY_REPAIR_H
