#ifndef ACCESS_MONITOR_H
#define ACCESS_MONITOR_H

#include "ns3/event-id.h"
#include "ns3/net-device.h"
#include "ns3/packet.h"

#include <cstdint>
#include <random>
#include <string>
#include <unordered_map>
#include <vector>

namespace ns3
{

class SatelliteForwardingApp;
class SatPacketHeader;

/**
 * Measures the access time of the store (--contentGeneration=fill-double):
 * how long a satellite waits for a stored object until every fragment of it
 * has passed.
 *
 * Requests arrive as a Poisson process, on average one every `meanInterval`
 * seconds in the whole constellation, each at a uniformly random satellite S.
 * A request is only made from `startTime` on and, if `requireFullQueues`,
 * once S has full storage queues (both storage levels active); otherwise it
 * is dropped. A request
 *  1. selects the object of a uniformly random stored copy in the storage
 *     queues of S. Every stored copy passes S once per round trip, so this is
 *     a uniformly random stored object, from any origin. Only copies that stay
 *     stored until the end of the request are taken (by their time to live);
 *  2. waits a uniformly random delay of up to GetMaxDelay() (at least one
 *     round trip), so that it starts at a random moment with respect to the
 *     copies of the object;
 *  3. looks into the data queues of S (fragments there are available at once)
 *     and then watches the packets S receives until every fragment of the
 *     object has passed, or for at most GetTimeout().
 *
 * Every request is written to access/access_requestsS<run>.csv:
 *   request      number of the request (same on all MPI ranks)
 *   sat          satellite S
 *   origin, object   the object: the satellite that created it and its object id
 *                there (the two halves of the object key)
 *   selected     time of the selection [s]
 *   start        time the request starts waiting (selected + delay) [s]
 *   first, complete   time the first fragment / every fragment was available (-1: never) [s]
 *   first_wait, complete_wait   first - start, complete - start (-1: never) [s]
 *   in_queue     fragments found in the queues of S at the start
 *   status       ok | timeout | none (no stored copy in the queues of S to select)
 *
 * The request sequence comes from a random generator of its own, seeded with
 * the run number and identical on all MPI ranks; every rank serves the
 * requests of its satellites, so no messages are needed. The monitor only
 * observes packets: the simulation runs exactly as without it.
 */
class AccessMonitor
{
  public:
    /// Parameters of the monitor.
    struct Config
    {
        double meanInterval{1.0}; ///< mean time between two requests in the constellation [s]
        double startTime{0.0};    ///< no requests before this time [s]
        /// Longest wait of a request and longest random delay before it starts
        /// [s]; it should exceed a round trip of the rings (Iridium: about
        /// 1.1 s, Starlink: several seconds). Both are at most a third of
        /// objectTtl.
        double timeout{10.0};
        /// Requests only at satellites whose storage queues are full (both
        /// storage levels active).
        bool requireFullQueues{true};
        uint64_t objectTtl{10000}; ///< time to live of the stored objects [s]
        uint32_t runNumber{0};     ///< names the output file
    };

    /// `apps[s]`: application of satellite `s`, nullptr if it runs on another MPI rank.
    AccessMonitor(std::vector<SatelliteForwardingApp*> apps, const Config& config);

    /// Schedules the requests up to `endTime` [s].
    void Start(double endTime);

    /// Longest random delay between selection and start of a request [s].
    double GetMaxDelay() const { return m_maxDelay; }
    /// Longest wait of a request [s].
    double GetTimeout() const { return m_timeout; }

  private:
    struct Request
    {
        uint64_t id{0};
        uint32_t sat{0};
        uint64_t object{0}; ///< object key (GetObject)
        double selected{0.0};
        double start{-1.0};
        double first{-1.0};
        std::vector<bool> seen; ///< per fragment
        uint32_t numSeen{0};
        uint32_t inQueue{0};
        EventId timeoutEvent;
    };

    /// Draws the next request (on every rank) and serves it if its satellite is local.
    void NextRequest();
    void Select(uint64_t id, uint32_t sat, double choice, double delay);
    void Begin(uint64_t id);
    void OnReceive(uint32_t sat, Ptr<const Packet> packet);
    /// Marks `fragment` of `object` if it belongs to `request`; returns true once all are there.
    bool Mark(Request& request, uint64_t object, uint32_t fragment);
    /// Object key of a stored copy: origin (upper 32 bits) and object id.
    static uint64_t GetObject(const SatPacketHeader& header);
    void Finish(uint64_t id, const char* status);
    void Log(const Request& request, double complete, const char* status) const;
    /// Uniform random number in [0, 1) from the request generator.
    double Uniform();

    std::vector<SatelliteForwardingApp*> m_apps;
    Config m_config;
    double m_maxDelay;
    double m_timeout;
    double m_endTime{0.0};
    uint64_t m_nextId{0};
    std::mt19937_64 m_random;
    std::unordered_map<uint64_t, Request> m_requests; ///< selected, not finished
    std::vector<std::vector<uint64_t>> m_watching;    ///< per satellite: requests waiting for their object
    std::string m_file;
};

} // namespace ns3

#endif // ACCESS_MONITOR_H
