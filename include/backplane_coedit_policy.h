/*
 * This program source code file is part of KiCad, a free EDA CAD application.
 *
 * This program is free software: you can redistribute it and/or modify it
 * under the terms of the GNU General Public License as published by the
 * Free Software Foundation, either version 3 of the License, or (at your
 * option) any later version.
 *
 * This program is distributed in the hope that it will be useful, but
 * WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

/*
 * Live co-editing (fork-only, docs/backplane/coedit.md): who may take back which change over the
 * API (UndoAgentChange), and the session owner's key.  Plain C++ (no wx), so the rules are tested
 * on their own (qa/tests/common/test_backplane_coedit_policy.cpp).
 */

#ifndef BACKPLANE_COEDIT_POLICY_H
#define BACKPLANE_COEDIT_POLICY_H

#include <kicommon.h>

#include <cstdint>
#include <string>
#include <vector>

namespace COEDIT
{

/// A change an undo would take back: the one asked for, or a newer one on the same items that goes
/// back first.
struct KICOMMON_API UNDO_ENTRY
{
    uint64_t    seq = 0;
    std::string actor;        ///< empty = the person
    std::string description;
};

/// Who asks an API undo.
struct KICOMMON_API UNDO_CALLER
{
    std::string actor;               ///< COEDIT::ActorForClient of its client name
    bool        sessionOwner = false;///< presented the session owner's key (see ClaimSessionOwner)
};

/// An actor's identity for ownership: "agent:t1#3" and "agent:t1" are one agent (a host may add a
/// '#' suffix per call; RecentItems strips it the same way).
KICOMMON_API std::string ActorIdentity( const std::string& aActor );

/**
 * Why aCaller may not take back aChange (and aDependents, the newer changes on the same items that
 * the undo takes back first), or an empty string when it may.
 *
 * - The person's changes are undone only in KiCad itself (Ctrl+Z, the Agents panel): never over the
 *   API, not even by a "person:" client or the session owner.
 * - A client undoes only its own actor's changes.
 * - The session owner (the host that runs the editor for the person, e.g. claud's session daemon:
 *   its console offers "Undo" on an agent's change) may also undo any agent's ("agent:") change.
 */
KICOMMON_API std::string UndoRefusal( const UNDO_CALLER& aCaller, const UNDO_ENTRY& aChange,
                                      const std::vector<UNDO_ENTRY>& aDependents );

/// The session owner's key: the launcher sets BACKPLANE_COEDIT_OWNER=claim in KiCad's environment,
/// then the first ClaimSessionOwner request gets a fresh random key; there is no second claim.  The
/// key is only ever in KiCad's memory and in the claimant's (never in a file or the environment).
class KICOMMON_API SESSION_OWNER
{
public:
    /// Whether this KiCad offers the claim at all (the environment variable, read once).
    static bool Enabled();

    /// A new key the first time (when enabled), else an empty string and aError says why.
    static std::string Claim( std::string& aError );

    /// True when aKey is the claimed key (compared in constant time).  An empty key never is.
    static bool Check( const std::string& aKey );

    /// For tests: forget the claim and set whether claiming is enabled.
    static void ResetForTesting( bool aEnabled );
};

} // namespace COEDIT

#endif
