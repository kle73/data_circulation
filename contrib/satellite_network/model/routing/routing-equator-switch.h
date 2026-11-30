#ifndef ROUTING_EQUATOR_SWITCH_H
#define ROUTING_EQUATOR_SWITCH_H

#include "../satellite-forwarding-app.h"
#include "../strategy-interfaces.h"

#include <cstdint>
#include <vector>

namespace ns3
{

/**
 * Strawman storage routing of Ott et al., "A Distributed Data Store in
 * Orbit" (LEO-NET '25): a copy goes once around its orbit and then moves to
 * the next orbit at a satellite close to the equator. There are no rings and
 * no ring switches; it serves as the baseline of the ablation runs.
 *
 * UP copies travel upwards in their orbit; after at least one full lap
 * (satellites-per-orbit hops) the first satellite within the latitude
 * threshold sends them to the right. DOWN copies do the same downwards and
 * to the left. The threshold is half the in-orbit spacing projected onto
 * latitude, |asin(sin(pi / satsPerOrbit) * sin(inclination))|, so that one
 * satellite of an orbit is below it around each equator crossing. The
 * cross-plane ISLs across the seam of a Walker-Star constellation are used
 * like any other, as on the static grid of the original evaluation.
 *
 * The hops a copy has made in its current orbit are kept in the epoch field
 * of the header, which this routing does not need otherwise.
 *
 * Only for --contentGeneration=fill-double. Storage queues are not regulated
 * (there are no switches, so the queues stay in their fill period: a new
 * object is stored whenever a storage queue has room).
 */
class RoutingEquatorSwitch : public RoutingStrategy
{
  public:
    void Init(SatelliteForwardingApp* app) override;
    bool OnReceive(Ptr<NetDevice> device,
                   Ptr<const Packet> packet,
                   uint16_t protocol,
                   const Address& sender) override;
    /// No broadcasts: an empty list.
    std::vector<Ptr<NetDevice>> GetBroadcastFirstHops() const override;
    /// There are no rings: nothing to do.
    void InitiateRingUpSwitch() override;
    void InitiateRingDownSwitch() override;

    /// Latitude threshold [rad] for `satsPerOrbit` satellites per orbit and inclination `inclinationDeg`.
    static double GetLatitudeThreshold(uint32_t satsPerOrbit, double inclinationDeg);

  private:
    /// Output device of a copy of `direction` that arrived on `device`;
    /// `hops` is updated to the hops made in the orbit the copy is sent into
    /// (0 when it leaves the orbit). nullptr: no rule.
    Ptr<NetDevice> Route(direction_t direction, Ptr<NetDevice> device, uint32_t& hops) const;
    /// True if this satellite is within the latitude threshold now.
    bool IsAtEquator() const;

    double m_latitudeThreshold{0.0}; ///< [rad]
};

} // namespace ns3

#endif // ROUTING_EQUATOR_SWITCH_H
