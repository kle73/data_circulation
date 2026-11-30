#ifndef INSPECTABLE_DROP_TAIL_QUEUE_H
#define INSPECTABLE_DROP_TAIL_QUEUE_H

#include "ns3/packet.h"
#include "ns3/queue.h"

#include <list>

namespace ns3
{

/**
 * FIFO packet queue that drops tail-end packets on overflow, like
 * DropTailQueue<Packet>, whose packets can also be inspected (and changed in
 * place) while they wait. The anchor cache (ContentAnchor) uses it to
 * overwrite stored copies in its storage queues; storage_in_space.cc installs
 * it on every ISL device.
 */
class InspectableDropTailQueue : public Queue<Packet>
{
  public:
    static TypeId GetTypeId();

    bool Enqueue(Ptr<Packet> item) override;
    Ptr<Packet> Dequeue() override;
    Ptr<Packet> Remove() override;
    Ptr<const Packet> Peek() const override;

    /// The packets in the queue, head first. A packet may be changed in
    /// place as long as its size stays the same.
    const std::list<Ptr<Packet>>& GetPackets() const { return GetContainer(); }
};

} // namespace ns3

#endif // INSPECTABLE_DROP_TAIL_QUEUE_H
