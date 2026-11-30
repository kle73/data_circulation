set(source_files
  model/constellation-config.cc
  model/ring-switch-scheduler.cc
  model/point-to-point-laser-channel.cc
  model/point-to-point-laser-helper.cc
  model/point-to-point-laser-net-device.cc
  model/point-to-point-laser-remote-channel.cc
  model/inspectable-drop-tail-queue.cc
  model/satellite-forwarding-app.cc
  model/routing/routing-ring-switch-walker-star.cc
  model/routing/routing-ring-switch-walker-delta.cc
  model/routing/routing-equator-switch.cc
  model/content/content-fill-double.cc
  model/access-monitor.cc
  model/repair/copy-monitor.cc
  model/repair/copy-repair.cc
)

set(header_files
  model/constellation-config.h
  model/strategy-interfaces.h
  model/ring-switch-scheduler.h
  model/point-to-point-laser-channel.h
  model/point-to-point-laser-helper.h
  model/point-to-point-laser-net-device.h
  model/point-to-point-laser-remote-channel.h
  model/inspectable-drop-tail-queue.h
  model/satellite-forwarding-app.h
  model/routing/routing-ring-switch-walker-star.h
  model/routing/routing-ring-switch-walker-delta.h
  model/routing/routing-equator-switch.h
  model/content/content-fill-double.h
  model/access-monitor.h
  model/repair/copy-monitor.h
  model/repair/copy-repair.h
)

build_lib(
  LIBNAME satellite_network
  SOURCE_FILES ${source_files}
  HEADER_FILES ${header_files}
  LIBRARIES_TO_LINK
    ${libpoint-to-point}
    ${libnetwork}
    ${libmpi}
    ${libcore}
    ${libmobility}
    ${libsatellite}
)
