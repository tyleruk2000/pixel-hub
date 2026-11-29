// ArduinoJson (MIT), included with GCC's -Wmaybe-uninitialized silenced for
// its headers only: GCC 13 at -O1 with sanitizers reports a false positive in
// ArduinoJson 7.4.3's CollectionIterator. Our own code stays under -Werror.
#pragma once

#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmaybe-uninitialized"
#pragma GCC diagnostic ignored "-Wconversion"
#endif
#include <ArduinoJson.h>
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic pop
#endif
