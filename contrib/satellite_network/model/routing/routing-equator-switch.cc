// Strawman storage routing (equator switch), see routing-equator-switch.h.
//
// Hop counting: the epoch field of a copy holds the number of hops it had
// made in its current orbit when it was sent. A copy that arrives on an
// in-orbit port has therefore made epoch + 1 hops in this orbit; a copy that
// arrives on a cross-plane port has just entered the orbit (0 hops). New
// copies (content, CreateSecondCopy) are sent into the orbit with epoch 0.

#include "routing-equator-switch.h"

#include "ns3/mobility-model.h"
#include "ns3/node.h"

#include <cmath>

namespace ns3
{

namespace
{

/// Codes in the log of unroutable packets.
constexpr int kUnroutableUp = 10;
constexpr int kUnroutableDown = 11;

} // namespace

double
RoutingEquatorSwitch::GetLatitudeThreshold(uint32_t satsPerOrbit, double inclinationDeg)
{
    return std::abs(std::asin(std::sin(M_PI / satsPerOrbit) * std::sin(inclinationDeg * M_PI / 180.0)));
}

void
RoutingEquatorSwitch::Init(SatelliteForwardingApp* app)
{
    RoutingStrategy::Init(app);
    NS_ABORT_MSG_IF(app->GetInclinationDeg() <= 0.0, "equator-switch needs the inclination of the orbits");
    m_latitudeThreshold = GetLatitudeThreshold(app->GetSatsPerOrbit(), app->GetInclinationDeg());
    // no rings: no satellite gets the enlarged ring queues
    app->SetRingUp(false);
    app->SetRingDown(false);
}

bool
RoutingEquatorSwitch::IsAtEquator() const
{
    const Vector pos = m_app->GetNode()->GetObject<MobilityModel>()->GetPosition();
    const double latitude = std::asin(pos.z / std::sqrt(pos.x * pos.x + pos.y * pos.y + pos.z * pos.z));
    return std::abs(latitude) <= m_latitudeThreshold;
}

Ptr<NetDevice>
RoutingEquatorSwitch::Route(direction_t direction, Ptr<NetDevice> device, uint32_t& hops) const
{
    const bool up = (direction == UP);
    // ports seen from a copy of this direction
    Ptr<NetDevice> along = up ? m_app->GetDevUp() : m_app->GetDevDown();     // on in this orbit
    Ptr<NetDevice> behind = up ? m_app->GetDevDown() : m_app->GetDevUp();    // arrives from this orbit
    Ptr<NetDevice> next = up ? m_app->GetDevRight() : m_app->GetDevLeft();   // to the next orbit
    Ptr<NetDevice> entered = up ? m_app->GetDevLeft() : m_app->GetDevRight(); // from the previous orbit

    if (device == entered)
    {
        hops = 0;
        return along;
    }
    if (device == behind)
    {
        const uint32_t made = hops + 1;
        if (made >= m_app->GetSatsPerOrbit() && IsAtEquator())
        {
            hops = 0;
            return next;
        }
        hops = made;
        return along;
    }
    return nullptr;
}

bool
RoutingEquatorSwitch::OnReceive(Ptr<NetDevice> device,
                                Ptr<const Packet> packet,
                                uint16_t protocol,
                                const Address& sender)
{
    if (protocol != SatelliteForwardingApp::kProtocolData)
    {
        return false;
    }
    Ptr<Packet> copy = packet->Copy();
    SatPacketHeader header;
    copy->RemoveHeader(header);
    const direction_t direction = static_cast<direction_t>(header.GetDirection());
    if (direction != UP && direction != DOWN)
    {
        return true; // dummies (and nothing else is sent by this routing)
    }

    // own copy back at its origin (false: an outdated copy, deleted)
    if (header.GetOrigin() == m_app->GetSatId() && !SatelliteForwardingApp::IsExpired(header) &&
        !m_app->PassOwnCopy(copy, header))
    {
        return true;
    }

    // expired copies: deleted or replaced by their origin
    if (m_app->ReplaceExpiredOwnCopy(header))
    {
        return true;
    }
    // a copy stored alone: create the missing copy in the other direction
    if (header.GetDupCode() > 0 && m_app->CreateSecondCopy(direction == UP ? DOWN : UP, header, 0))
    {
        header.SetDupCode(0);
    }

    const uint32_t lastHop = header.GetLastHop();
    uint32_t hops = header.GetEpoch();
    Ptr<NetDevice> out = Route(direction, device, hops);
    if (!out)
    {
        m_app->LogUnroutable(direction == UP ? kUnroutableUp : kUnroutableDown, lastHop);
        return true;
    }
    if (out == m_app->GetDevUp() || out == m_app->GetDevDown())
    {
        m_app->RegulateStorageQueue(direction);
    }
    header.SetEpoch(hops);
    header.SetLastHop(m_app->GetSatId());
    copy->AddHeader(header);
    m_app->ForwardPacket(out, copy);
    return true;
}

std::vector<Ptr<NetDevice>>
RoutingEquatorSwitch::GetBroadcastFirstHops() const
{
    return {};
}

void
RoutingEquatorSwitch::InitiateRingUpSwitch()
{
}

void
RoutingEquatorSwitch::InitiateRingDownSwitch()
{
}

} // namespace ns3
