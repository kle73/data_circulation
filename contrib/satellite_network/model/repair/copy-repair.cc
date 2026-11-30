#include "copy-repair.h"

#include "copy-monitor.h"

#include "../satellite-forwarding-app.h"

#include "ns3/abort.h"
#include "ns3/channel.h"
#include "ns3/mobility-model.h"
#include "ns3/node.h"
#include "ns3/point-to-point-laser-net-device.h"
#include "ns3/simulator.h"
#include "ns3/uinteger.h"

#include <algorithm>

namespace ns3
{

namespace
{

/// Interval of the check for lost copies [s].
constexpr double kCheckInterval = 0.1;
/// Length of one window of the lap measurement [s] (the estimate covers the last one to two windows).
constexpr double kLapWindow = 30.0;
/// Speed of light [m/s].
constexpr double kSpeedOfLight = 299792458.0;

} // namespace

// ─────────────────────────────────────────────────────────────────────────────
// RepairGenerationTag
// ─────────────────────────────────────────────────────────────────────────────

NS_OBJECT_ENSURE_REGISTERED(RepairGenerationTag);

TypeId
RepairGenerationTag::GetTypeId()
{
    static TypeId tid = TypeId("ns3::RepairGenerationTag")
                            .SetParent<Tag>()
                            .SetGroupName("SatelliteNetwork")
                            .AddConstructor<RepairGenerationTag>();
    return tid;
}

TypeId
RepairGenerationTag::GetInstanceTypeId() const
{
    return GetTypeId();
}

uint32_t
RepairGenerationTag::GetSerializedSize() const
{
    return 4;
}

void
RepairGenerationTag::Serialize(TagBuffer buffer) const
{
    buffer.WriteU32(m_generation);
}

void
RepairGenerationTag::Deserialize(TagBuffer buffer)
{
    m_generation = buffer.ReadU32();
}

void
RepairGenerationTag::Print(std::ostream& os) const
{
    os << "generation=" << m_generation;
}

// ─────────────────────────────────────────────────────────────────────────────
// CopyRepair
// ─────────────────────────────────────────────────────────────────────────────

CopyRepair::Mode
CopyRepair::ParseMode(const std::string& mode)
{
    if (mode == "monitor")
    {
        return Mode::MONITOR;
    }
    if (mode == "reinsert")
    {
        return Mode::REINSERT;
    }
    NS_FATAL_ERROR("Unknown copy repair mode: " << mode << " (monitor | reinsert)");
}

CopyRepair::CopyRepair(SatelliteForwardingApp* app, CopyMonitor* monitor, const Config& config)
    : m_app(app),
      m_monitor(monitor),
      m_config(config)
{
    NS_ABORT_MSG_IF(!(m_config.timeoutLaps >= 1.0), "CopyRepair: the timeout must be at least one lap");
    NS_ABORT_MSG_IF(!(m_config.switchLaps >= 0.0), "CopyRepair: the extra laps must not be negative");
    if (m_monitor)
    {
        m_monitor->SetRepair(this);
    }
}

void
CopyRepair::Start()
{
    // A-priori lap: every satellite once, each hop with the in-plane
    // propagation delay and the queueing delay of a full storage queue.
    Ptr<NetDevice> up = m_app->GetDevUp();
    Ptr<Channel> channel = up->GetChannel();
    Ptr<NetDevice> peer = (channel->GetDevice(0) == up) ? channel->GetDevice(1) : channel->GetDevice(0);
    const double distance = CalculateDistance(up->GetNode()->GetObject<MobilityModel>()->GetPosition(),
                                              peer->GetNode()->GetObject<MobilityModel>()->GetPosition());
    Ptr<PointToPointLaserNetDevice> laser = DynamicCast<PointToPointLaserNetDevice>(up);
    UintegerValue mtu;
    UintegerValue share;
    UintegerValue shareBroadcast;
    laser->GetAttribute("Mtu", mtu);
    laser->GetAttribute("TrafficShare", share);
    laser->GetAttribute("TrafficShareBroadcast", shareBroadcast);
    NS_ABORT_MSG_IF(share.Get() == 0, "CopyRepair: the stored copies need data slots (--trafficShare > 0)");
    // one TDMA slot carries one packet (MTU + 2 bytes PPP header)
    const double slot = (mtu.Get() + 2) * 8.0 / static_cast<double>(laser->GetDataRate().GetBitRate());
    const double perPacket = slot * static_cast<double>(share.Get() + shareBroadcast.Get()) / share.Get();
    m_aprioriLap = m_app->GetNumSatellites() *
                   (distance / kSpeedOfLight + static_cast<double>(m_app->GetFillLevel()) * perPacket);
    m_windowStart = Simulator::Now().GetSeconds();
    Simulator::Schedule(Seconds(kCheckInterval), &CopyRepair::Check, this);
}

double
CopyRepair::GetLap(direction_t direction) const
{
    return std::max(m_aprioriLap, m_lap[direction == DOWN ? 1 : 0].Get());
}

uint64_t
CopyRepair::GetNumWaiting(direction_t direction) const
{
    if (m_config.mode != Mode::REINSERT)
    {
        return 0;
    }
    const int index = (direction == DOWN) ? 1 : 0;
    uint64_t waiting = 0;
    for (const auto& entry : m_fragments)
    {
        waiting += entry.second.copies[index].lost ? 1 : 0;
    }
    return waiting;
}

bool
CopyRepair::IsExpired(const Fragment& fragment) const
{
    return static_cast<uint64_t>(Simulator::Now().GetMilliSeconds()) - fragment.creationTimeMs >
           fragment.ttlS * 1000;
}

void
CopyRepair::MakeHeader(uint32_t id, const Fragment& fragment, direction_t direction, SatPacketHeader& header) const
{
    header.SetId(id);
    header.SetOrigin(m_app->GetSatId());
    header.SetCreationTimeMs(fragment.creationTimeMs);
    header.SetTtl(fragment.ttlS);
    header.SetDirection(direction);
    header.SetEpoch(m_app->GetInsertionEpoch(direction));
    header.SetObjectId(fragment.objectId);
    header.SetFragmentId(fragment.fragmentId);
    header.SetLastHop(m_app->GetSatId());
    header.SetDupCode(0);
}

void
CopyRepair::OnInserted(const SatPacketHeader& header)
{
    Fragment& fragment = m_fragments[header.GetId()];
    fragment.objectId = header.GetObjectId();
    fragment.fragmentId = header.GetFragmentId();
    fragment.creationTimeMs = header.GetCreationTimeMs();
    fragment.ttlS = header.GetTtl();
    Copy& copy = fragment.copies[header.GetDirection() == DOWN ? 1 : 0];
    copy = Copy{};
    copy.lastSeen = Simulator::Now().GetSeconds();
    copy.expected = true;
}

bool
CopyRepair::OnPass(Ptr<const Packet> packet, const SatPacketHeader& header)
{
    auto it = m_fragments.find(header.GetId());
    if (it == m_fragments.end())
    {
        return true;
    }
    const direction_t direction = static_cast<direction_t>(header.GetDirection());
    Copy& copy = it->second.copies[direction == DOWN ? 1 : 0];
    RepairGenerationTag tag;
    const uint32_t generation = packet->PeekPacketTag(tag) ? tag.GetGeneration() : 0;
    const double now = Simulator::Now().GetSeconds();

    if (generation < copy.generation)
    {
        if (copy.lost)
        {
            // the repair is still waiting, but the copy was not lost: cancel it
            copy.generation = generation;
            copy.lost = false;
            copy.lastSeen = now;
            copy.expected = true;
            if (m_monitor)
            {
                m_monitor->OnFalseDetection(header, generation);
            }
            return true;
        }
        return false; // outdated: its repair is already in the ring
    }

    if (copy.lost)
    {
        // monitor: found lost, but it passes after all
        copy.lost = false;
        if (m_monitor)
        {
            m_monitor->OnFalseDetection(header, generation);
        }
    }
    else if (copy.expected && !m_app->HasRingSwitch(direction, copy.lastSeen, now))
    {
        FadingMax& lap = m_lap[direction == DOWN ? 1 : 0];
        lap.current = std::max(lap.current, now - copy.lastSeen);
    }
    copy.lastSeen = now;
    copy.expected = true;
    return true;
}

void
CopyRepair::Forget(const SatPacketHeader& header)
{
    auto it = m_fragments.find(header.GetId());
    if (it == m_fragments.end())
    {
        return;
    }
    it->second.copies[header.GetDirection() == DOWN ? 1 : 0] = Copy{};
    if (!it->second.copies[0].expected && !it->second.copies[1].expected)
    {
        m_fragments.erase(it);
    }
}

void
CopyRepair::Check()
{
    const double now = Simulator::Now().GetSeconds();
    if (now - m_windowStart >= kLapWindow)
    {
        for (FadingMax& lap : m_lap)
        {
            lap.previous = lap.current;
            lap.current = 0.0;
        }
        m_windowStart = now;
    }

    for (auto it = m_fragments.begin(); it != m_fragments.end();)
    {
        Fragment& fragment = it->second;
        if (IsExpired(fragment))
        {
            it = m_fragments.erase(it); // the origin no longer keeps the object
            continue;
        }
        for (direction_t direction : {UP, DOWN})
        {
            Copy& copy = fragment.copies[direction == DOWN ? 1 : 0];
            if (!copy.expected || copy.lost)
            {
                continue;
            }
            const double lap = GetLap(direction);
            double timeout = m_config.timeoutLaps * lap;
            if (m_app->HasRingSwitch(direction, copy.lastSeen - lap, now))
            {
                timeout += m_config.switchLaps * lap;
            }
            if (now - copy.lastSeen <= timeout)
            {
                continue;
            }
            copy.lost = true;
            if (m_config.mode == Mode::REINSERT)
            {
                copy.generation++;
                m_waiting[direction == DOWN ? 1 : 0].push_back(it->first);
            }
            if (m_monitor)
            {
                SatPacketHeader header;
                MakeHeader(it->first, fragment, direction, header);
                m_monitor->OnDetected(header, copy.generation);
            }
        }
        ++it;
    }

    if (m_config.mode == Mode::REINSERT)
    {
        ReinsertWhileFilling();
    }
    Simulator::Schedule(Seconds(kCheckInterval), &CopyRepair::Check, this);
}

void
CopyRepair::ReinsertWhileFilling()
{
    for (direction_t direction : {UP, DOWN})
    {
        if (!m_app->IsInsertionPaused(direction) && !m_app->IsInsertionBlocked(direction))
        {
            const uint64_t room = m_app->GetFillingSpace(direction);
            if (room > 0)
            {
                Reinsert(direction, room);
            }
        }
    }
}

uint64_t
CopyRepair::Reinsert(direction_t direction, uint64_t room)
{
    std::deque<uint32_t>& waiting = m_waiting[direction == DOWN ? 1 : 0];
    Ptr<NetDevice> device = (direction == UP) ? m_app->GetDevUp() : m_app->GetDevDown();
    uint64_t written = 0;
    while (written < room && !waiting.empty())
    {
        const uint32_t id = waiting.front();
        waiting.pop_front();
        auto it = m_fragments.find(id);
        if (it == m_fragments.end())
        {
            continue; // expired or deleted meanwhile
        }
        Fragment& fragment = it->second;
        Copy& copy = fragment.copies[direction == DOWN ? 1 : 0];
        if (!copy.lost || IsExpired(fragment))
        {
            continue; // cancelled (the copy passed after all) or expired
        }
        SatPacketHeader header;
        MakeHeader(id, fragment, direction, header);
        Ptr<Packet> packet = Create<Packet>(SatelliteForwardingApp::kPayloadSize);
        packet->AddHeader(header);
        RepairGenerationTag tag;
        tag.SetGeneration(copy.generation);
        packet->AddPacketTag(tag);
        device->Send(packet, device->GetBroadcast(), SatelliteForwardingApp::kProtocolData);
        copy.lost = false;
        copy.lastSeen = Simulator::Now().GetSeconds();
        if (m_monitor)
        {
            m_monitor->OnReinserted(header, copy.generation);
        }
        written++;
    }
    return written;
}

} // namespace ns3
