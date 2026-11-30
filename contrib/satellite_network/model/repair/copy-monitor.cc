#include "copy-monitor.h"

#include "copy-repair.h"

#include "../satellite-forwarding-app.h"

#include "ns3/mpi-interface.h"
#include "ns3/simulator.h"

#include <cstdio>
#include <fcntl.h>
#include <unistd.h>

namespace ns3
{

namespace
{

/// Interval of the statistics lines [s].
constexpr double kStatisticsInterval = 1.0;
/// Events are written once this many bytes are buffered (and every second).
constexpr std::size_t kFlushBytes = 1 << 16;

/// Appends `data` to `file` with a single write: lines of several MPI ranks
/// writing the same file do not mix.
void
AppendToFile(const std::string& file, const std::string& data)
{
    if (data.empty())
    {
        return;
    }
    const int fd = ::open(file.c_str(), O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (fd < 0)
    {
        return;
    }
    std::size_t written = 0;
    while (written < data.size())
    {
        const ssize_t n = ::write(fd, data.data() + written, data.size() - written);
        if (n <= 0)
        {
            break;
        }
        written += static_cast<std::size_t>(n);
    }
    ::close(fd);
}

void
CreateFile(const std::string& file, const char* header)
{
    FILE* f = std::fopen(file.c_str(), "w");
    if (f)
    {
        std::fputs(header, f);
        std::fclose(f);
    }
}

} // namespace

CopyMonitor::CopyMonitor(SatelliteForwardingApp* app, const Config& config)
    : m_app(app),
      m_config(config)
{
}

CopyMonitor::~CopyMonitor()
{
    Flush();
}

void
CopyMonitor::Start()
{
    const std::string run = std::to_string(m_app->GetRunNumber());
    m_statsFile = SatelliteForwardingApp::OutputPath("repair/copy_statsS" + run + ".csv");
    m_eventsFile = SatelliteForwardingApp::OutputPath("repair/copy_eventsS" + run + ".csv");
    if (MpiInterface::GetSystemId() == 0 && m_app->GetSatId() == 0)
    {
        CreateFile(m_statsFile,
                   "node,time,inserted,second,reinserted,lost,dropped,deleted,detected,false_detected,"
                   "false_reinserted,tracked,waiting_up,waiting_down,lap_up,lap_down\n");
        if (m_config.traceEvery > 0)
        {
            CreateFile(m_eventsFile, "time,node,event,origin,id,object,fragment,direction,generation\n");
        }
    }
    Simulator::Schedule(Seconds(kStatisticsInterval), &CopyMonitor::WriteStatistics, this);
}

void
CopyMonitor::Flush()
{
    if (!m_buffer.empty())
    {
        AppendToFile(m_eventsFile, m_buffer);
        m_buffer.clear();
    }
}

bool
CopyMonitor::IsTraced(uint16_t /* origin */, uint32_t objectId) const
{
    return m_config.traceEvery > 0 && objectId % m_config.traceEvery == 0;
}

void
CopyMonitor::Event(const char* event, const SatPacketHeader& header, uint32_t generation)
{
    if (!IsTraced(header.GetOrigin(), header.GetObjectId()))
    {
        return;
    }
    char line[160];
    const int n = std::snprintf(line,
                                sizeof(line),
                                "%.6f,%u,%s,%u,%u,%u,%u,%u,%u\n",
                                Simulator::Now().GetSeconds(),
                                static_cast<uint32_t>(m_app->GetSatId()),
                                event,
                                static_cast<uint32_t>(header.GetOrigin()),
                                header.GetId(),
                                header.GetObjectId(),
                                header.GetFragmentId(),
                                static_cast<uint32_t>(header.GetDirection()),
                                generation);
    if (n > 0)
    {
        m_buffer.append(line, static_cast<std::size_t>(n));
    }
    if (m_buffer.size() >= kFlushBytes)
    {
        Flush();
    }
}

bool
CopyMonitor::PeekStoredCopy(Ptr<const Packet> packet, SatPacketHeader& header)
{
    if (packet->GetSize() < header.GetSerializedSize())
    {
        return false;
    }
    packet->PeekHeader(header);
    return header.GetDirection() == UP || header.GetDirection() == DOWN;
}

uint32_t
CopyMonitor::GetGeneration(Ptr<const Packet> packet)
{
    RepairGenerationTag tag;
    return packet->PeekPacketTag(tag) ? tag.GetGeneration() : 0;
}

void
CopyMonitor::OnInserted(const SatPacketHeader& header)
{
    m_inserted++;
    Event("insert", header, 0);
}

void
CopyMonitor::OnReinserted(const SatPacketHeader& header, uint32_t generation)
{
    m_reinserted++;
    Event("reinsert", header, generation);
}

void
CopyMonitor::OnDeleted(const SatPacketHeader& header, const char* reason, uint32_t generation)
{
    m_deleted++;
    if (std::string(reason) == "outdated")
    {
        m_falseReinserted++;
    }
    Event(reason, header, generation);
}

void
CopyMonitor::OnDetected(const SatPacketHeader& header, uint32_t generation)
{
    m_detected++;
    Event("detect", header, generation);
}

void
CopyMonitor::OnFalseDetection(const SatPacketHeader& header, uint32_t generation)
{
    m_falseDetected++;
    Event("false_detect", header, generation);
}

void
CopyMonitor::OnSecondCopy(const SatPacketHeader& header)
{
    m_second++;
    Event("second", header, 0);
}

void
CopyMonitor::OnLost(Ptr<const Packet> packet)
{
    SatPacketHeader header;
    if (PeekStoredCopy(packet, header))
    {
        m_lost++;
        Event("lost", header, GetGeneration(packet));
    }
}

void
CopyMonitor::OnDropped(Ptr<const Packet> packet)
{
    SatPacketHeader header;
    if (PeekStoredCopy(packet, header))
    {
        m_dropped++;
        Event("dropped", header, GetGeneration(packet));
    }
}

void
CopyMonitor::OnReceive(Ptr<const Packet> packet)
{
    if (!m_config.traceSeen)
    {
        return;
    }
    SatPacketHeader header;
    if (PeekStoredCopy(packet, header) && IsTraced(header.GetOrigin(), header.GetObjectId()) &&
        m_seen.insert((static_cast<uint64_t>(header.GetOrigin()) << 32) | header.GetId()).second)
    {
        Event("seen", header, GetGeneration(packet));
    }
}

void
CopyMonitor::WriteStatistics()
{
    char line[320];
    const int n =
        std::snprintf(line,
                      sizeof(line),
                      "%u,%.3f,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%.4f,%.4f\n",
                      static_cast<uint32_t>(m_app->GetSatId()),
                      Simulator::Now().GetSeconds(),
                      static_cast<unsigned long>(m_inserted),
                      static_cast<unsigned long>(m_second),
                      static_cast<unsigned long>(m_reinserted),
                      static_cast<unsigned long>(m_lost),
                      static_cast<unsigned long>(m_dropped),
                      static_cast<unsigned long>(m_deleted),
                      static_cast<unsigned long>(m_detected),
                      static_cast<unsigned long>(m_falseDetected),
                      static_cast<unsigned long>(m_falseReinserted),
                      static_cast<unsigned long>(m_repair ? m_repair->GetNumTracked() : 0),
                      static_cast<unsigned long>(m_repair ? m_repair->GetNumWaiting(UP) : 0),
                      static_cast<unsigned long>(m_repair ? m_repair->GetNumWaiting(DOWN) : 0),
                      m_repair ? m_repair->GetLap(UP) : 0.0,
                      m_repair ? m_repair->GetLap(DOWN) : 0.0);
    if (n > 0)
    {
        AppendToFile(m_statsFile, std::string(line, static_cast<std::size_t>(n)));
    }
    Flush();
    Simulator::Schedule(Seconds(kStatisticsInterval), &CopyMonitor::WriteStatistics, this);
}

} // namespace ns3
