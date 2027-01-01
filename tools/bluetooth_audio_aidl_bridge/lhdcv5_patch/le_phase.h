/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The stack's 10 ms send timer runs on its own grid, unrelated to the CIG
 * anchor the controller transmits on. Where the send lands inside that
 * interval decides whether a packet waits ~13 ms or ~23 ms for its credit
 * back, and the phase is picked afresh every time a stream starts.
 *
 * Both halves of that are measured here, from the two hooks that already sit
 * on the path: how many packets a stream has in flight when it sends, and how
 * long each one waits for its credit. Reading them from inside the process
 * keeps the pair consistent and does not depend on capturing HCI.
 *
 * The CIG runs three subevents with a flush timeout of two intervals, so a
 * packet either clears its own ISO event or waits for the next one, and the
 * measured latency falls into two clusters an interval apart. The share that
 * lands in the far cluster is what the phase actually decides, and it is the
 * one number worth controlling on.
 *
 * Nothing here changes the timer; it only measures.
 */

#pragma once

#include <cstdint>

namespace le_phase {

// Samples behind each reported mean. Zero restores the default.
void SetReportWindow(uint32_t samples);

// A stream is named by its credit counter, which both hooks can point at.
// `in_flight` counts the packet being reserved, as an HCI trace would.
void NoteSend(const void* stream, uint32_t in_flight, uint32_t packets);

// Credits the controller just returned for that stream.
void NoteCompletion(const void* stream, uint32_t packets);

// Of the packets measured since this was last called, the share that waited
// past their own ISO event, in parts per thousand, taken from whichever
// stream fared worst, and the share that waited past the one after that.
// The first is what the phase decides. The second is what the link decides:
// retransmissions push packets further than an interval, and no phase helps
// with that. False until at least one window has completed, so a caller
// polling faster than the window simply waits.
bool TakeWorstLateShare(uint32_t* per_mille, uint32_t* far_per_mille);

}  // namespace le_phase
