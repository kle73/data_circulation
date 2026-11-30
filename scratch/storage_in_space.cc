// Storage in Space: main program.
//
// Reads the TLE file of the constellation, creates one node per satellite with
// its orbit (SGP4) mobility model, connects the satellites with laser ISLs,
// installs a SatelliteForwardingApp on every satellite of this MPI rank, sets
// up the ring-switch scheduler (and optionally the access monitor) and runs
// the simulation.
//
// Routing (--routingAlgorithm):
//   ring-switch-walker-star    rings with relocations, Walker-Star (Iridium)
//   ring-switch-walker-delta   rings with relocations, Walker-Delta (Starlink)
//   equator-switch             baseline without rings: plane change near the equator
// Content (--contentGeneration):
//   fill-double                the store: every object as an UP and a DOWN copy
//   broadcast                  every object is broadcast to all satellites instead
// Loss and decay runs: --linkLossRate, --generationStop, --fillPeriodEnd,
// --copyRepair, --copyStats, --traceEvery (see CopyMonitor and CopyRepair).
//
// Node id = orbit * satellitesPerOrbit + position in the orbit. The TLE file
// must therefore be grouped by orbit and sorted by mean anomaly within each
// orbit.

#include "ns3/access-monitor.h"
#include "ns3/core-module.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-laser-helper.h"
#include "ns3/ring-switch-scheduler.h"
#include "ns3/routing-equator-switch.h"
#include "ns3/routing-ring-switch-walker-delta.h"
#include "ns3/satellite-forwarding-app.h"
#include "ns3/satellite-position-mobility-model.h"
#include "ns3/satellite.h"

#ifdef NS3_MPI
#include "ns3/mpi-interface.h"
#endif

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <limits>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("StorageInSpace");

namespace
{

struct TleEntry
{
    std::string name;
    std::string line1;
    std::string line2;
};

struct TleData
{
    uint32_t numOrbits{0};
    uint32_t satellitesPerOrbit{0};
    std::vector<TleEntry> entries;
};

/// Reads a TLE file: first line "<orbits> <satellites per orbit>", then three
/// lines (name, line 1, line 2) per satellite.
TleData
ReadTleFile(const std::string& path)
{
    std::ifstream file(path);
    if (!file.is_open())
    {
        throw std::runtime_error("Cannot open TLE file: " + path);
    }

    TleData data;
    std::string line;
    std::getline(file, line);
    std::istringstream(line) >> data.numOrbits >> data.satellitesPerOrbit;

    std::string name;
    std::string line1;
    std::string line2;
    while (std::getline(file, name))
    {
        if (name.empty())
        {
            continue;
        }
        if (!std::getline(file, line1) || !std::getline(file, line2))
        {
            throw std::runtime_error("Truncated TLE file: " + path);
        }
        data.entries.push_back({name, line1, line2});
    }
    if (data.entries.size() != static_cast<std::size_t>(data.numOrbits) * data.satellitesPerOrbit)
    {
        throw std::runtime_error("TLE entry count does not match the header: " + path);
    }
    return data;
}

/// MPI rank (within its orbit) of the satellite at `position`: every orbit is
/// split into `ranksPerOrbit` consecutive blocks; the first blocks get one
/// satellite more if the orbit cannot be split evenly.
uint32_t
RankInOrbit(uint32_t position, uint32_t satellitesPerOrbit, uint32_t ranksPerOrbit)
{
    const uint32_t small = satellitesPerOrbit / ranksPerOrbit;
    const uint32_t numLarge = satellitesPerOrbit % ranksPerOrbit;
    const uint32_t large = small + 1;
    if (position < numLarge * large)
    {
        return position / large;
    }
    return numLarge + (position - numLarge * large) / small;
}

} // namespace

int
main(int argc, char* argv[])
{
    // ── Parameters ───────────────────────────────────────────────────────────
    // Relative paths are relative to the folder the simulation runs in.
    std::string tleDir = "scratch/satellite-simulation-data";
    std::string constellation = "iridium";
    std::string routingAlgorithm = "ring-switch-walker-star";
    std::string contentGeneration = "fill-double";
    const std::vector<std::string> broadcastAlgorithms = RoutingRingSwitchDelta::GetBroadcastAlgorithmNames();
    std::string broadcastAlgorithm = broadcastAlgorithms.front();
    std::string outDir = "mysim_results";
    double simDurationS = 40.0;
    double islDataRateMbps = 80000.0;
    uint32_t islQueueSize = 4000;
    uint32_t maxQueueFillLevel = 1;
    uint32_t objectSize = 10;
    uint64_t objectTtl = 10000;
    uint32_t trafficShare = 2;
    uint32_t trafficShareBroadcast = 1;
    uint32_t numRanksPerOrbit = 2;
    uint32_t runNumber = 0;
    // similarity scaling (1: full size, see SatelliteForwardingAppParams::scale)
    uint32_t scale = 1;
    // queue headroom and design switches (ablation runs; the defaults are the normal design)
    uint64_t queueHeadroom = SatelliteForwardingApp::kQueueHeadroom;
    uint64_t ringQueueHeadroom = SatelliteForwardingApp::kRingQueueHeadroom;
    bool delayMatching = true;
    bool storageLevels = true;
    double switchMargin = std::numeric_limits<double>::quiet_NaN(); // NaN: value of the constellation
    std::string switchRule = "link";
    double orbitOffset = 0.0;
    // loss and decay runs
    double linkLossRate = 0.0;
    double generationStop = std::numeric_limits<double>::infinity();
    double fillPeriodEnd = std::numeric_limits<double>::infinity();
    bool copyStats = false;
    uint32_t traceEvery = 0;
    bool traceSeen = false;
    std::string copyRepair = "none";
    double repairTimeout = 1.25;
    double repairSwitchLaps = 1.0;
    std::string switchInsertion = "pause";
    // access time measurement of the stored objects (off with 0)
    double accessInterval = 0.0;
    double accessStart = 0.0;
    double accessTimeout = 10.0;
    bool nullMessage = true;

    CommandLine cmd;
    cmd.AddValue("tleDir", "Folder containing tle-<constellation>.txt", tleDir);
    cmd.AddValue("constellation", "Constellation (iridium | starlink)", constellation);
    cmd.AddValue("routingAlgorithm",
                 "ring-switch-walker-star | ring-switch-walker-delta | equator-switch (baseline without rings: "
                 "plane changes near the equator, fill-double only)",
                 routingAlgorithm);
    cmd.AddValue("contentGeneration",
                 "fill-double (the store: every object as an UP and a DOWN copy) | broadcast (every object is "
                 "broadcast to all satellites instead)",
                 contentGeneration);
    std::string broadcastAlgorithmList;
    for (const std::string& name : broadcastAlgorithms)
    {
        broadcastAlgorithmList += (broadcastAlgorithmList.empty() ? "" : " | ") + name;
    }
    cmd.AddValue("broadcastAlgorithm",
                 "Broadcast algorithm of ring-switch-walker-delta: " + broadcastAlgorithmList,
                 broadcastAlgorithm);
    cmd.AddValue("outDir", "Folder for all output files (relative to the run folder, or absolute)", outDir);
    cmd.AddValue("simDur", "Simulation duration [s]", simDurationS);
    cmd.AddValue("islRate", "ISL data rate [Mbps]", islDataRateMbps);
    cmd.AddValue("islQueue", "ISL queue size [packets]", islQueueSize);
    cmd.AddValue("maxQueueFillLevel", "Fill level of the storage queues [% of islQueue]", maxQueueFillLevel);
    cmd.AddValue("objectSize", "Packets per object", objectSize);
    cmd.AddValue("ttl", "Time to live of stored objects [s]", objectTtl);
    cmd.AddValue("trafficShare",
                 "TDMA slots per period for the data (storage) queue of each laser device",
                 trafficShare);
    cmd.AddValue("trafficShareBroadcast",
                 "TDMA slots per period for the broadcast queue of each laser device "
                 "(0: the data queue gets the whole link)",
                 trafficShareBroadcast);
    cmd.AddValue("numRanksPerOrbit", "MPI ranks per orbit", numRanksPerOrbit);
    cmd.AddValue("runNumber", "Appended to the names of the output files", runNumber);
    cmd.AddValue("scale",
                 "Scales the run down by this factor: the ISL rate (in bit/s divisible by it), the ISL queue size "
                 "and the packet counts of the queues are divided by it and the objects are generated as much "
                 "slower, all times stay the same (1: full size)",
                 scale);
    cmd.AddValue("queueHeadroom",
                 "Extra queue space above --islQueue of every queue [packets, full size; scaled by --scale]",
                 queueHeadroom);
    cmd.AddValue("ringQueueHeadroom",
                 "Extra queue space of the ring queues for the Doppler backlog [packets, full size; scaled by "
                 "--scale]; a ring queue gets at least --queueHeadroom",
                 ringQueueHeadroom);
    cmd.AddValue("delayMatching",
                 "Ring switches: fill the new ring path with dummies so that it is not faster than the old one "
                 "(false: ablation run without delay matching)",
                 delayMatching);
    cmd.AddValue("storageLevels",
                 "Keep the storage queues at their levels and store new objects only in room freed by deletions "
                 "(false: ablation run, a new object is stored whenever a storage queue has room)",
                 storageLevels);
    cmd.AddValue("switchMargin",
                 "Ring switches start this long after the switch condition holds [s]; negative: before it holds "
                 "(ablation run). Default: value of the constellation (iridium 50, starlink 10)",
                 switchMargin);
    cmd.AddValue("orbitOffset",
                 "Start the orbits this many seconds after the TLE epoch [s, negative = before it]: t = 0 of the "
                 "simulation is TLE epoch + orbitOffset. Moves all satellites along their orbits and with them the "
                 "ring switch times; the initial ring rows stay those of the TLE epoch, so keep the offset well "
                 "below one switch period (a switch that became due before t = 0 fires at t = 1 s). "
                 "0 = the TLE positions (default)",
                 orbitOffset);
    cmd.AddValue("switchRule",
                 "When a ring switch is due (the margin is added to it): link = every ISL of the new ring row is "
                 "longer than the one it replaces (default); ring = the new ring row is in total longer "
                 "than the current one (switching makes the ring longer)",
                 switchRule);
    cmd.AddValue("linkLossRate",
                 "Probability that a packet is lost on an ISL, independently on every hop and for every packet "
                 "(0: no losses)",
                 linkLossRate);
    cmd.AddValue("generationStop",
                 "No new objects from this time on [s]; objects still waiting for room then are discarded "
                 "(default: never; e.g. fill the store, then watch it)",
                 generationStop);
    cmd.AddValue("fillPeriodEnd",
                 "End the fill period of the storage queues at this time [s] at the latest (default: 30 s after "
                 "the guard of the ring's first switch); from then on the levels hold (a queue whose level is not "
                 "set yet gets the fill level). For runs that end before the first relocation",
                 fillPeriodEnd);
    cmd.AddValue("copyStats",
                 "Count the stored copies per satellite and second: inserted, lost, dropped, repaired, ... "
                 "(repair/copy_statsS<run>.csv; on with --traceEvery > 0 or --copyRepair)",
                 copyStats);
    cmd.AddValue("traceEvery",
                 "Trace every n-th object of every satellite copy by copy (repair/copy_eventsS<run>.csv; 0: none)",
                 traceEvery);
    cmd.AddValue("traceSeen",
                 "Also log the first pass of every traced fragment at every satellite (reach; many lines)",
                 traceSeen);
    cmd.AddValue("copyRepair",
                 "Repair of lost copies by their origin, without feedback: none | monitor (lost copies are only "
                 "counted) | reinsert (the origin writes them again into the room they left)",
                 copyRepair);
    cmd.AddValue("repairTimeout",
                 "Copy repair: a copy is lost once it has not passed its origin for this many laps (>= 1)",
                 repairTimeout);
    cmd.AddValue("repairSwitchLaps",
                 "Copy repair: extra laps of the timeout if a switch of the copy's ring started in that time",
                 repairSwitchLaps);
    cmd.AddValue("switchInsertion",
                 "Storing and deleting copies around a ring switch: pause (every satellite pauses during the "
                 "switch guard) | local (a satellite pauses a direction during the switch guard only while its "
                 "own storage queue of that direction is still filling; once its level holds it keeps storing, "
                 "deleting and repairing) | free (no pause; ablation, unsafe while queues are filling)",
                 switchInsertion);
    cmd.AddValue("accessInterval",
                 "Access monitor (fill-double): mean time between two object requests in the constellation [s] "
                 "(0: off)",
                 accessInterval);
    cmd.AddValue("accessStart", "Access monitor: no requests before this time [s]", accessStart);
    cmd.AddValue("accessTimeout",
                 "Access monitor: longest wait of a request and longest random delay before it starts [s] "
                 "(more than a ring round trip; at most --ttl / 3)",
                 accessTimeout);
    cmd.AddValue("nullmsg", "MPI synchronisation: null messages (true) or distributed (false)", nullMessage);
    cmd.Parse(argc, argv);

    const bool equatorSwitch = (routingAlgorithm == "equator-switch");
    if (routingAlgorithm != "ring-switch-walker-star" && routingAlgorithm != "ring-switch-walker-delta" &&
        !equatorSwitch)
    {
        NS_FATAL_ERROR("Unknown --routingAlgorithm=" << routingAlgorithm
                                                     << " (ring-switch-walker-star | ring-switch-walker-delta | "
                                                        "equator-switch)");
    }
    if (contentGeneration != "fill-double" && contentGeneration != "broadcast")
    {
        NS_FATAL_ERROR("Unknown --contentGeneration=" << contentGeneration << " (fill-double | broadcast)");
    }
    const bool store = (contentGeneration == "fill-double");
    NS_ABORT_MSG_IF(equatorSwitch && !store, "--routingAlgorithm=equator-switch needs --contentGeneration=fill-double");
    NS_ABORT_MSG_IF(!std::isfinite(orbitOffset), "--orbitOffset must be a number of seconds");
    NS_ABORT_MSG_IF(switchRule != "link" && switchRule != "ring",
                    "--switchRule must be link or ring, not " << switchRule);
    NS_ABORT_MSG_IF(equatorSwitch && switchRule != "link",
                    "--switchRule has no effect with --routingAlgorithm=equator-switch (no ring switches)");
    NS_ABORT_MSG_IF(equatorSwitch && !std::isnan(switchMargin),
                    "--switchMargin has no effect with --routingAlgorithm=equator-switch (no ring switches)");
    // loss and decay runs
    NS_ABORT_MSG_IF(linkLossRate < 0.0 || linkLossRate >= 1.0, "--linkLossRate must be in [0, 1)");
    NS_ABORT_MSG_IF(!(generationStop > 0.0), "--generationStop must be positive");
    NS_ABORT_MSG_IF(!(fillPeriodEnd > 0.0), "--fillPeriodEnd must be positive");
    NS_ABORT_MSG_IF(std::isfinite(fillPeriodEnd) && !storageLevels, "--fillPeriodEnd needs the storage levels");
    NS_ABORT_MSG_IF(copyRepair != "none" && copyRepair != "monitor" && copyRepair != "reinsert",
                    "Unknown --copyRepair=" << copyRepair << " (none | monitor | reinsert)");
    NS_ABORT_MSG_IF(!store && (copyStats || traceEvery > 0 || copyRepair != "none"),
                    "--copyStats, --traceEvery and --copyRepair need --contentGeneration=fill-double");
    NS_ABORT_MSG_IF(copyRepair != "none" && trafficShare == 0,
                    "--copyRepair needs data slots: --trafficShare > 0");
    NS_ABORT_MSG_IF(!(repairTimeout >= 1.0), "--repairTimeout must be at least 1 (laps)");
    NS_ABORT_MSG_IF(!(repairSwitchLaps >= 0.0), "--repairSwitchLaps must not be negative");
    NS_ABORT_MSG_IF(switchInsertion != "pause" && switchInsertion != "local" && switchInsertion != "free",
                    "Unknown --switchInsertion=" << switchInsertion << " (pause | local | free)");
    NS_ABORT_MSG_IF(traceSeen && traceEvery == 0, "--traceSeen needs --traceEvery > 0");
    // access monitor
    NS_ABORT_MSG_IF(accessInterval < 0, "--accessInterval must not be negative");
    NS_ABORT_MSG_IF(accessTimeout <= 0, "--accessTimeout must be positive");
    NS_ABORT_MSG_IF(accessInterval > 0 && !store,
                    "The access monitor (--accessInterval) measures stored objects: use --contentGeneration="
                    "fill-double");
    if (std::find(broadcastAlgorithms.begin(), broadcastAlgorithms.end(), broadcastAlgorithm) ==
        broadcastAlgorithms.end())
    {
        NS_FATAL_ERROR("Unknown --broadcastAlgorithm=" << broadcastAlgorithm << " (" << broadcastAlgorithmList
                                                       << ")");
    }
    NS_ABORT_MSG_IF(trafficShare == 0 && trafficShareBroadcast == 0,
                    "--trafficShare and --trafficShareBroadcast cannot both be 0");
    NS_ABORT_MSG_IF(numRanksPerOrbit == 0, "--numRanksPerOrbit must be at least 1");

    // ── Scaling ──────────────────────────────────────────────────────────────
    // A run scaled down by --scale stands for the full-size run: the ISL rate,
    // the ISL queue size and the object rate are divided by the scale, and so
    // are the packet and object counts of the applications
    // (SatelliteForwardingAppParams::scale). Every queueing delay stays the
    // same: the run keeps the times of the full-size run with `scale` times
    // fewer packets.
    NS_ABORT_MSG_IF(scale == 0, "--scale must be at least 1");
    const auto fullRateBps = static_cast<uint64_t>(std::llround(islDataRateMbps * 1e6));
    NS_ABORT_MSG_IF(fullRateBps % scale != 0, "--islRate must be divisible by --scale (in bit/s)");
    const uint64_t islRateBps = fullRateBps / scale;
    const uint32_t fullQueueSize = islQueueSize;
    if (scale > 1)
    {
        islDataRateMbps = static_cast<double>(islRateBps) / 1e6;
        islQueueSize = static_cast<uint32_t>(SatelliteForwardingApp::ScaleDown(islQueueSize, scale));
    }

    SatelliteForwardingApp::SetOutputDir(outDir);

    // ── MPI ──────────────────────────────────────────────────────────────────
#ifdef NS3_MPI
    GlobalValue::Bind("SimulatorImplementationType",
                      StringValue(nullMessage ? "ns3::NullMessageSimulatorImpl"
                                              : "ns3::DistributedSimulatorImpl"));
    MpiInterface::Enable(&argc, &argv);
    const uint32_t systemId = MpiInterface::GetSystemId();
    const uint32_t systemCount = MpiInterface::GetSize();
#else
    const uint32_t systemId = 0;
    const uint32_t systemCount = 1;
#endif

    // ── Constellation ────────────────────────────────────────────────────────
    const TleData tle = ReadTleFile(tleDir + "/tle-" + constellation + ".txt");
    const uint32_t numOrbits = tle.numOrbits;
    const uint32_t satsPerOrbit = tle.satellitesPerOrbit;
    const uint32_t numSats = numOrbits * satsPerOrbit;
    auto satId = [satsPerOrbit](uint32_t orbit, uint32_t position) { return orbit * satsPerOrbit + position; };

    if (systemId == 0)
    {
        std::cout << "[StorageInSpace]  orbits=" << numOrbits << "  sats/orbit=" << satsPerOrbit
                  << "  total=" << numSats << "  MPI ranks=" << systemCount << std::endl;
        std::error_code ec;
        const std::filesystem::path outAbs =
            std::filesystem::absolute(SatelliteForwardingApp::GetOutputDir(), ec);
        std::cout << "[StorageInSpace]  output folder: "
                  << (ec ? SatelliteForwardingApp::GetOutputDir() : outAbs.lexically_normal().string())
                  << std::endl;
        std::cout << "[StorageInSpace]  ISL slots per period: data " << trafficShare << ", broadcast "
                  << trafficShareBroadcast << "  -> data queue gets "
                  << islDataRateMbps * trafficShare / (trafficShare + trafficShareBroadcast) / 1000.0 << " of "
                  << islDataRateMbps / 1000.0 << " Gbps" << std::endl;
        if (scale > 1)
        {
            std::cout << "[StorageInSpace]  scaled down by " << scale << ": ISL rate " << fullRateBps / 1e9
                      << " -> " << islRateBps / 1e9 << " Gbps, ISL queue " << fullQueueSize << " -> "
                      << islQueueSize << " packets, queue headroom " << queueHeadroom << " -> "
                      << SatelliteForwardingApp::ScaleDownHeadroom(queueHeadroom, scale)
                      << ", ring queue headroom " << ringQueueHeadroom << " -> "
                      << SatelliteForwardingApp::ScaleDownHeadroom(ringQueueHeadroom, scale)
                      << ", objects generated and inserted " << scale << " times slower" << std::endl;
        }
        if (queueHeadroom != SatelliteForwardingApp::kQueueHeadroom ||
            ringQueueHeadroom != SatelliteForwardingApp::kRingQueueHeadroom)
        {
            std::cout << "[StorageInSpace]  queue headroom " << queueHeadroom << ", ring queue headroom "
                      << ringQueueHeadroom << " packets (full size)" << std::endl;
        }
        if (contentGeneration == "broadcast" && routingAlgorithm == "ring-switch-walker-delta")
        {
            std::cout << "[StorageInSpace]  broadcast algorithm: " << broadcastAlgorithm << std::endl;
        }
        if (std::isfinite(fillPeriodEnd))
        {
            std::cout << "[StorageInSpace]  fill period ends at " << fillPeriodEnd
                      << " s at the latest (levels hold from then on)" << std::endl;
        }
        if (switchInsertion == "local")
        {
            std::cout << "[StorageInSpace]  switch insertion: local (a satellite pauses storing and deleting "
                         "around a switch only while its queue is still filling)"
                      << std::endl;
        }
        else if (switchInsertion == "free")
        {
            std::cout << "[StorageInSpace]  switch insertion: free (ablation: no pause around switches)"
                      << std::endl;
        }
        if (std::isfinite(generationStop))
        {
            std::cout << "[StorageInSpace]  generation stop: no new objects after " << generationStop << " s"
                      << std::endl;
        }
        if (copyRepair != "none")
        {
            std::cout << "[StorageInSpace]  copy repair: " << copyRepair << ", timeout " << repairTimeout
                      << " laps (+" << repairSwitchLaps << " if a switch of the ring started in that time)"
                      << std::endl;
        }
        if (copyStats || traceEvery > 0 || copyRepair != "none")
        {
            std::cout << "[StorageInSpace]  copy statistics: repair/copy_statsS" << runNumber << ".csv";
            if (traceEvery > 0)
            {
                std::cout << ", every " << traceEvery << ". object traced (repair/copy_eventsS" << runNumber
                          << ".csv" << (traceSeen ? ", with first passes at every satellite" : "") << ")";
            }
            std::cout << std::endl;
        }
        if (linkLossRate > 0.0)
        {
            std::cout << "[StorageInSpace]  link loss rate " << linkLossRate
                      << " per packet and ISL hop (lost packets: packet_stats/experiment4/link_lossS" << runNumber
                      << ".csv)" << std::endl;
        }
    }
    if (systemCount != 1 && systemCount != numOrbits * numRanksPerOrbit)
    {
        NS_FATAL_ERROR("Run with 1 process or with exactly " << numOrbits * numRanksPerOrbit
                                                              << " processes (orbits x numRanksPerOrbit)");
    }

    NodeContainer nodes;
    nodes.Create(numSats);
    if (systemCount > 1)
    {
        for (uint32_t orbit = 0; orbit < numOrbits; orbit++)
        {
            for (uint32_t position = 0; position < satsPerOrbit; position++)
            {
                const uint32_t rank =
                    orbit * numRanksPerOrbit + RankInOrbit(position, satsPerOrbit, numRanksPerOrbit);
                nodes.Get(satId(orbit, position))->SetAttribute("SystemId", UintegerValue(rank));
            }
        }
    }

    // Every rank needs the mobility of all nodes (the ISL delays depend on it).
    for (uint32_t i = 0; i < numSats; i++)
    {
        Ptr<Satellite> satellite = CreateObject<Satellite>();
        satellite->SetName(tle.entries[i].name);
        satellite->SetTleInfo(tle.entries[i].line1, tle.entries[i].line2);

        MobilityHelper mobility;
        mobility.SetMobilityModel("ns3::SatellitePositionMobilityModel",
                                  "SatellitePositionHelper",
                                  SatellitePositionHelperValue(SatellitePositionHelper(satellite)));
        mobility.Install(nodes.Get(i));
        if (orbitOffset != 0.0)
        {
            DynamicCast<SatellitePositionMobilityModel>(nodes.Get(i)->GetObject<MobilityModel>())
                ->SetStartTime(satellite->GetTleEpoch() + Seconds(orbitOffset));
        }
    }

    // ── ISLs ─────────────────────────────────────────────────────────────────
    PointToPointLaserHelper laser;
    // drop-tail queues whose packets the access monitor can look into
    laser.SetQueue("ns3::InspectableDropTailQueue<Packet>",
                   "MaxSize",
                   QueueSizeValue(QueueSize(std::to_string(islQueueSize) + "p")));
    laser.SetDeviceAttribute("DataRate", DataRateValue(DataRate(islRateBps)));
    // Payload + header = 1542 bytes. With an MTU of 1548 a TDMA slot (MTU + 2
    // bytes PPP header) lasts a whole number of nanoseconds at the usual rates.
    const uint32_t mtu = SatelliteForwardingApp::kPayloadSize + SatPacketHeader().GetSerializedSize() + 6;
    laser.SetDeviceAttribute("Mtu", UintegerValue(mtu));
    laser.SetDeviceAttribute("TrafficShare", UintegerValue(trafficShare));
    laser.SetDeviceAttribute("TrafficShareBroadcast", UintegerValue(trafficShareBroadcast));

    std::vector<Ptr<NetDevice>> devUp(numSats);
    std::vector<Ptr<NetDevice>> devDown(numSats);
    std::vector<Ptr<NetDevice>> devRight(numSats);
    std::vector<Ptr<NetDevice>> devLeft(numSats);
    // for the ring-switch scheduler
    std::vector<uint32_t> rightPartner(numSats, UINT32_MAX);

    const std::string islFile = SatelliteForwardingApp::OutputPath("positions/isl_connections.csv");
    FILE* islLog = (systemId == 0) ? std::fopen(islFile.c_str(), "w") : nullptr;

    // Up / down: consecutive satellites of an orbit (the TLE order is the
    // order along the orbit).
    for (uint32_t orbit = 0; orbit < numOrbits; orbit++)
    {
        for (uint32_t position = 0; position < satsPerOrbit; position++)
        {
            const uint32_t a = satId(orbit, position);
            const uint32_t b = satId(orbit, (position + 1) % satsPerOrbit);
            NetDeviceContainer devices = laser.Install(nodes.Get(a), nodes.Get(b));
            devUp[a] = devices.Get(0);
            devDown[b] = devices.Get(1);
            if (islLog)
            {
                std::fprintf(islLog, "Node %u --- UP --- %u\n", a, b);
            }
        }
    }

    // Right / left: every satellite is connected to one satellite of the next
    // orbit. Greedy minimum-distance matching on the initial positions: all
    // pairs sorted by distance, a pair is taken if both satellites are free.
    auto distance = [&nodes](uint32_t a, uint32_t b) {
        const Vector pa = nodes.Get(a)->GetObject<MobilityModel>()->GetPosition();
        const Vector pb = nodes.Get(b)->GetObject<MobilityModel>()->GetPosition();
        return CalculateDistance(pa, pb);
    };
    for (uint32_t orbit = 0; orbit < numOrbits; orbit++)
    {
        const uint32_t next = (orbit + 1) % numOrbits;
        struct Candidate
        {
            double distance;
            uint32_t p;
            uint32_t q;
        };

        std::vector<Candidate> candidates;
        candidates.reserve(static_cast<std::size_t>(satsPerOrbit) * satsPerOrbit);
        for (uint32_t p = 0; p < satsPerOrbit; p++)
        {
            for (uint32_t q = 0; q < satsPerOrbit; q++)
            {
                candidates.push_back({distance(satId(orbit, p), satId(next, q)), p, q});
            }
        }
        std::sort(candidates.begin(), candidates.end(), [](const Candidate& x, const Candidate& y) {
            return x.distance < y.distance;
        });

        std::vector<bool> usedP(satsPerOrbit, false);
        std::vector<bool> usedQ(satsPerOrbit, false);
        uint32_t matched = 0;
        for (const Candidate& c : candidates)
        {
            if (matched == satsPerOrbit)
            {
                break;
            }
            if (usedP[c.p] || usedQ[c.q])
            {
                continue;
            }
            usedP[c.p] = true;
            usedQ[c.q] = true;
            matched++;

            const uint32_t a = satId(orbit, c.p);
            const uint32_t b = satId(next, c.q);
            NetDeviceContainer devices = laser.Install(nodes.Get(a), nodes.Get(b));
            devRight[a] = devices.Get(0);
            devLeft[b] = devices.Get(1);
            rightPartner[a] = b;
            if (islLog)
            {
                std::fprintf(islLog, "Node %u --- Right --- %u\n", a, b);
            }
        }
        NS_ABORT_MSG_IF(matched != satsPerOrbit, "Right/left matching failed for orbit " << orbit);
    }
    if (islLog)
    {
        std::fclose(islLog);
    }

    // ── Applications ─────────────────────────────────────────────────────────
    SatelliteForwardingAppParams params;
    params.satellitesPerOrbit = satsPerOrbit;
    params.numSatellites = numSats;
    params.routingAlgorithm = routingAlgorithm;
    params.contentGeneration = contentGeneration;
    params.broadcastAlgorithm = broadcastAlgorithm;
    params.constellation = MakeConstellationConfig(constellation);
    params.maxQueueFillLevel = maxQueueFillLevel;
    params.objectSize = objectSize;
    params.objectTtl = objectTtl;
    params.runNumber = runNumber;
    params.scale = scale;
    params.queueHeadroom = queueHeadroom;
    params.ringQueueHeadroom = ringQueueHeadroom;
    params.delayMatching = delayMatching;
    params.storageLevels = storageLevels;
    params.linkLossRate = linkLossRate;
    params.generationStop = generationStop;
    params.fillPeriodEnd = fillPeriodEnd;
    params.copyStats = copyStats;
    params.traceEvery = traceEvery;
    params.traceSeen = traceSeen;
    params.copyRepair = copyRepair;
    params.switchInsertion = switchInsertion;
    params.repairTimeoutLaps = repairTimeout;
    params.repairSwitchLaps = repairSwitchLaps;
    // inclination [deg]: columns 9-16 of TLE line 2 (all satellites of a shell share it)
    params.inclinationDeg = std::stod(tle.entries.front().line2.substr(8, 8));
    const double constellationMargin = params.constellation.safetyMarginS;
    if (!std::isnan(switchMargin))
    {
        params.constellation.safetyMarginS = switchMargin;
    }
    params.constellation.switchWholeRing = (switchRule == "ring");
    if (systemId == 0)
    {
        std::string ablation;
        if (!delayMatching)
        {
            ablation += ", no delay matching";
        }
        if (!storageLevels)
        {
            ablation += ", no storage levels";
        }
        if (!std::isnan(switchMargin) && switchMargin != constellationMargin)
        {
            std::ostringstream margin;
            margin << ", switch margin " << switchMargin << " s instead of " << constellationMargin << " s";
            ablation += margin.str();
        }
        if (switchRule == "ring")
        {
            ablation += ", switch rule ring (whole new ring longer) instead of link";
        }
        if (orbitOffset != 0.0)
        {
            std::ostringstream offset;
            offset << ", orbits start at TLE epoch " << (orbitOffset > 0 ? "+ " : "- ") << std::abs(orbitOffset)
                   << " s";
            ablation += offset.str();
        }
        if (!ablation.empty())
        {
            std::cout << "[StorageInSpace]  ablation: " << ablation.substr(2) << std::endl;
        }
        // A queue filled exactly to its limit drops the next packet that
        // arrives before one has left: storage queues need room above their level.
        const uint64_t fillLevel = static_cast<uint64_t>(maxQueueFillLevel) * islQueueSize / 100;
        if (fillLevel >= islQueueSize + SatelliteForwardingApp::ScaleDownHeadroom(queueHeadroom, scale))
        {
            std::cout << "[StorageInSpace]  WARNING: the storage queues have no room above their fill level ("
                      << fillLevel << " packets, queue limit " << islQueueSize << " + headroom "
                      << SatelliteForwardingApp::ScaleDownHeadroom(queueHeadroom, scale)
                      << "): the circulating stream will be dropped; use --queueHeadroom > 0 or a lower "
                         "--maxQueueFillLevel"
                      << std::endl;
        }
        if (equatorSwitch)
        {
            std::cout << "[StorageInSpace]  equator-switch: no rings, plane change after one lap at the first "
                         "satellite within "
                      << RoutingEquatorSwitch::GetLatitudeThreshold(satsPerOrbit, params.inclinationDeg) * 180.0 /
                             M_PI
                      << " deg latitude (inclination " << params.inclinationDeg << " deg)" << std::endl;
        }
    }

    // indexed by node id, nullptr for the satellites of other ranks
    std::vector<SatelliteForwardingApp*> apps(numSats, nullptr);
    for (uint32_t i = 0; i < numSats; i++)
    {
        Ptr<Node> node = nodes.Get(i);
        if (systemCount > 1 && node->GetSystemId() != systemId)
        {
            continue;
        }
        params.devUp = devUp[i];
        params.devDown = devDown[i];
        params.devRight = devRight[i];
        params.devLeft = devLeft[i];

        Ptr<SatelliteForwardingApp> app = CreateObject<SatelliteForwardingApp>();
        app->Setup(params);
        node->AddApplication(app);
        app->SetStartTime(Seconds(0.0));
        app->SetStopTime(Seconds(simDurationS));
        apps[i] = PeekPointer(app);
    }

    // ── Ring switches ────────────────────────────────────────────────────────
    // (none for equator-switch, which has no rings)
    RingSwitchScheduler ringScheduler(params.constellation, satsPerOrbit, numOrbits, nodes, rightPartner, apps);
    if (!equatorSwitch)
    {
        ringScheduler.ScheduleSwitches(simDurationS);
    }

    // ── Access monitor (optional) ────────────────────────────────────────────
    std::unique_ptr<AccessMonitor> accessMonitor;
    if (accessInterval > 0)
    {
        AccessMonitor::Config config;
        config.meanInterval = accessInterval;
        config.startTime = accessStart;
        config.timeout = accessTimeout;
        // The store fills its rings: requests only where the storage queues are full.
        config.requireFullQueues = true;
        config.objectTtl = objectTtl;
        config.runNumber = runNumber;
        accessMonitor = std::make_unique<AccessMonitor>(apps, config);
        accessMonitor->Start(simDurationS);
    }

    // ── Run ──────────────────────────────────────────────────────────────────
    Simulator::Stop(Seconds(simDurationS));
    Simulator::Run();
    Simulator::Destroy();

#ifdef NS3_MPI
    MpiInterface::Disable();
#endif

    if (systemId == 0)
    {
        std::cout << "[StorageInSpace] Done." << std::endl;
    }
    return 0;
}
