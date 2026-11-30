#include "access-monitor.h"

#include "inspectable-drop-tail-queue.h"
#include "satellite-forwarding-app.h"

#include "ns3/mpi-interface.h"
#include "ns3/point-to-point-laser-net-device.h"
#include "ns3/ppp-header.h"
#include "ns3/simulator.h"

#include <algorithm>
#include <cmath>
#include <cstdio>

namespace ns3
{

namespace
{

/// Data queue of `device`, whose packets the monitor looks at.
InspectableDropTailQueue*
DataQueue(Ptr<NetDevice> device)
{
    Ptr<Queue<Packet>> queue = DynamicCast<PointToPointLaserNetDevice>(device)->GetQueue();
    InspectableDropTailQueue* inspectable = dynamic_cast<InspectableDropTailQueue*>(PeekPointer(queue));
    NS_ABORT_MSG_IF(!inspectable, "AccessMonitor needs ns3::InspectableDropTailQueue<Packet> as ISL queue");
    return inspectable;
}

bool
IsStoredCopy(const SatPacketHeader& header)
{
    return header.GetDirection() == UP || header.GetDirection() == DOWN;
}

/// Header of a packet waiting in a device queue (it starts with the PPP header).
SatPacketHeader
ReadQueuedHeader(Ptr<const Packet> queued)
{
    Ptr<Packet> copy = queued->Copy();
    PppHeader ppp;
    copy->RemoveHeader(ppp);
    SatPacketHeader header;
    copy->PeekHeader(header);
    return header;
}

/// Time the copy of `header` expires [s].
double
ExpiryTime(const SatPacketHeader& header)
{
    return header.GetCreationTimeMs() / 1000.0 + static_cast<double>(header.GetTtl());
}

} // namespace

AccessMonitor::AccessMonitor(std::vector<SatelliteForwardingApp*> apps, const Config& config)
    : m_apps(std::move(apps)),
      m_config(config),
      m_maxDelay(std::min(config.timeout, config.objectTtl / 3.0)),
      m_timeout(std::min(config.timeout, config.objectTtl / 3.0)),
      m_random(0x5AC0E55ULL + config.runNumber),
      m_watching(m_apps.size())
{
    NS_ABORT_MSG_IF(config.meanInterval <= 0, "AccessMonitor: the mean request interval must be positive");
    NS_ABORT_MSG_IF(config.timeout <= 0, "AccessMonitor: the timeout must be positive");
    m_file = SatelliteForwardingApp::OutputPath("access/access_requestsS" + std::to_string(config.runNumber) +
                                                ".csv");
    if (MpiInterface::GetSystemId() == 0)
    {
        FILE* f = std::fopen(m_file.c_str(), "w");
        if (f)
        {
            std::fputs("request,sat,origin,object,selected,start,first,complete,first_wait,complete_wait,in_queue,"
                       "status\n",
                       f);
            std::fclose(f);
        }
        std::printf("[AccessMonitor] one request every %.3f s on average from %.1f s, delay up to %.1f s, "
                    "timeout %.1f s%s\n",
                    config.meanInterval,
                    config.startTime,
                    m_maxDelay,
                    m_timeout,
                    config.requireFullQueues ? "" : " (storage queues need not be full)");
    }
    for (uint32_t sat = 0; sat < m_apps.size(); sat++)
    {
        if (m_apps[sat])
        {
            m_apps[sat]->SetReceiveObserver([this, sat](Ptr<const Packet> packet) { OnReceive(sat, packet); });
        }
    }
}

void
AccessMonitor::Start(double endTime)
{
    m_endTime = endTime;
    Simulator::Schedule(Seconds(-std::log(1.0 - Uniform()) * m_config.meanInterval),
                        &AccessMonitor::NextRequest,
                        this);
}

double
AccessMonitor::Uniform()
{
    return (m_random() >> 11) * 0x1.0p-53;
}

void
AccessMonitor::NextRequest()
{
    // Every rank draws every request, so that all ranks have the same sequence.
    const uint64_t id = m_nextId++;
    const uint32_t sat = std::min<uint32_t>(static_cast<uint32_t>(Uniform() * m_apps.size()), m_apps.size() - 1);
    const double choice = Uniform();
    const double delay = Uniform() * m_maxDelay;
    const double next = -std::log(1.0 - Uniform()) * m_config.meanInterval;
    if (m_apps[sat])
    {
        Select(id, sat, choice, delay);
    }
    if (Simulator::Now().GetSeconds() + next < m_endTime)
    {
        Simulator::Schedule(Seconds(next), &AccessMonitor::NextRequest, this);
    }
}

void
AccessMonitor::Select(uint64_t id, uint32_t sat, double choice, double delay)
{
    SatelliteForwardingApp* app = m_apps[sat];
    const double now = Simulator::Now().GetSeconds();
    if (now < m_config.startTime ||
        (m_config.requireFullQueues && (!app->IsLevelActive(UP) || !app->IsLevelActive(DOWN))))
    {
        return; // too early, or the storage around this satellite is not full yet
    }
    Request request;
    request.id = id;
    request.sat = sat;
    request.selected = now;

    // objects of the stored copies in the storage queues that stay stored until the request ends
    std::vector<uint64_t> candidates;
    const double end = now + delay + m_timeout;
    for (Ptr<NetDevice> device : {app->GetDevUp(), app->GetDevDown()})
    {
        for (const Ptr<Packet>& packet : DataQueue(device)->GetPackets())
        {
            const SatPacketHeader header = ReadQueuedHeader(packet);
            if (IsStoredCopy(header) && ExpiryTime(header) > end)
            {
                candidates.push_back(GetObject(header));
            }
        }
    }
    if (candidates.empty())
    {
        Log(request, -1.0, "none");
        return;
    }
    request.object =
        candidates[std::min(static_cast<std::size_t>(choice * candidates.size()), candidates.size() - 1)];
    request.start = now + delay;
    m_requests.emplace(id, request);
    Simulator::Schedule(Seconds(delay), &AccessMonitor::Begin, this, id);
}

uint64_t
AccessMonitor::GetObject(const SatPacketHeader& header)
{
    // origin in the upper 32 bits, object id of that origin in the lower
    return (static_cast<uint64_t>(header.GetOrigin()) << 32) | header.GetObjectId();
}

bool
AccessMonitor::Mark(Request& request, uint64_t object, uint32_t fragment)
{
    if (object == request.object && fragment < request.seen.size() && !request.seen[fragment])
    {
        request.seen[fragment] = true;
        request.numSeen++;
        if (request.first < 0)
        {
            request.first = Simulator::Now().GetSeconds();
        }
    }
    return request.numSeen == request.seen.size();
}

void
AccessMonitor::Begin(uint64_t id)
{
    Request& request = m_requests.at(id);
    SatelliteForwardingApp* app = m_apps[request.sat];
    request.seen.assign(app->GetObjectSize(), false);

    // fragments that wait in the queues of the satellite right now
    for (Ptr<NetDevice> device : {app->GetDevUp(), app->GetDevDown(), app->GetDevLeft(), app->GetDevRight()})
    {
        for (const Ptr<Packet>& packet : DataQueue(device)->GetPackets())
        {
            const SatPacketHeader header = ReadQueuedHeader(packet);
            if (IsStoredCopy(header))
            {
                Mark(request, GetObject(header), header.GetFragmentId());
            }
        }
    }
    request.inQueue = request.numSeen;
    if (request.numSeen == request.seen.size())
    {
        Finish(id, "ok");
        return;
    }
    m_watching[request.sat].push_back(id);
    request.timeoutEvent = Simulator::Schedule(Seconds(m_timeout), &AccessMonitor::Finish, this, id, "timeout");
}

void
AccessMonitor::OnReceive(uint32_t sat, Ptr<const Packet> packet)
{
    const std::vector<uint64_t>& watching = m_watching[sat];
    if (watching.empty())
    {
        return;
    }
    SatPacketHeader header;
    packet->PeekHeader(header);
    if (!IsStoredCopy(header))
    {
        return;
    }
    const uint64_t object = GetObject(header);
    std::vector<uint64_t> complete;
    for (uint64_t id : watching)
    {
        if (Mark(m_requests.at(id), object, header.GetFragmentId()))
        {
            complete.push_back(id);
        }
    }
    for (uint64_t id : complete)
    {
        Finish(id, "ok");
    }
}

void
AccessMonitor::Finish(uint64_t id, const char* status)
{
    auto it = m_requests.find(id);
    if (it == m_requests.end())
    {
        return;
    }
    Request& request = it->second;
    request.timeoutEvent.Cancel();
    const bool complete = request.numSeen == request.seen.size();
    Log(request, complete ? Simulator::Now().GetSeconds() : -1.0, status);
    std::vector<uint64_t>& watching = m_watching[request.sat];
    watching.erase(std::remove(watching.begin(), watching.end(), id), watching.end());
    m_requests.erase(it);
}

void
AccessMonitor::Log(const Request& request, double complete, const char* status) const
{
    auto wait = [&request](double t) { return (t < 0 || request.start < 0) ? -1.0 : t - request.start; };
    FILE* f = std::fopen(m_file.c_str(), "a");
    if (f)
    {
        std::fprintf(f,
                     "%lu,%u,%u,%u,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%u,%s\n",
                     static_cast<unsigned long>(request.id),
                     request.sat,
                     static_cast<uint32_t>(request.object >> 32),
                     static_cast<uint32_t>(request.object & 0xFFFFFFFFULL),
                     request.selected,
                     request.start,
                     request.first,
                     complete,
                     wait(request.first),
                     wait(complete),
                     request.inQueue,
                     status);
        std::fclose(f);
    }
}

} // namespace ns3
