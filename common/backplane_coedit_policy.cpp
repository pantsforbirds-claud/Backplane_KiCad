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

#include <backplane_coedit_policy.h>

#include <cstdlib>
#include <random>


namespace COEDIT
{

std::string ActorIdentity( const std::string& aActor )
{
    return aActor.substr( 0, aActor.find( '#' ) );
}


namespace
{
bool isAgent( const std::string& aActor )
{
    return aActor.rfind( "agent:", 0 ) == 0;
}


std::string describe( const UNDO_ENTRY& aEntry )
{
    std::string out = "change " + std::to_string( aEntry.seq );

    if( !aEntry.description.empty() )
        out += " ('" + aEntry.description + "')";

    return out;
}


std::string refusal( const UNDO_CALLER& aCaller, const UNDO_ENTRY& aEntry, bool aDependent )
{
    std::string what = describe( aEntry );
    std::string because = aDependent ? " changes the same items after it" : "";

    if( aEntry.actor.empty() )
    {
        return aDependent
                       ? "the person's " + what + because
                                 + "; only the person takes their changes back, in KiCad"
                       : what + " is the person's; only the person takes it back, in KiCad (Ctrl+Z)";
    }

    if( ActorIdentity( aEntry.actor ) == ActorIdentity( aCaller.actor ) )
        return std::string();

    if( aCaller.sessionOwner && isAgent( aEntry.actor ) )
        return std::string();

    std::string mine = aCaller.actor.empty() ? std::string( "the person's, through the API" )
                                             : "'" + aCaller.actor + "'";

    return what + " by '" + aEntry.actor + "'" + because
           + "; a client takes back only its own changes (yours are " + mine + ")";
}
} // namespace


std::string UndoRefusal( const UNDO_CALLER& aCaller, const UNDO_ENTRY& aChange,
                         const std::vector<UNDO_ENTRY>& aDependents )
{
    if( std::string why = refusal( aCaller, aChange, false ); !why.empty() )
        return why + "; nothing undone";

    for( const UNDO_ENTRY& dep : aDependents )
    {
        if( std::string why = refusal( aCaller, dep, true ); !why.empty() )
            return describe( aChange ) + " cannot be taken back alone: " + why + "; nothing undone";
    }

    return std::string();
}


namespace
{
struct OWNER_STATE
{
    bool        read = false;
    bool        enabled = false;
    bool        claimed = false;
    std::string key;
};


OWNER_STATE& ownerState()
{
    static OWNER_STATE s;

    if( !s.read )
    {
        s.read = true;
        const char* v = std::getenv( "BACKPLANE_COEDIT_OWNER" );
        s.enabled = v && std::string( v ) == "claim";
    }

    return s;
}
} // namespace


bool SESSION_OWNER::Enabled()
{
    return ownerState().enabled;
}


std::string SESSION_OWNER::Claim( std::string& aError )
{
    OWNER_STATE& s = ownerState();

    if( !s.enabled )
    {
        aError = "this KiCad has no session owner (its launcher did not set BACKPLANE_COEDIT_OWNER=claim)";
        return std::string();
    }

    if( s.claimed )
    {
        aError = "the session owner was claimed already";
        return std::string();
    }

    std::random_device                 rd;
    std::uniform_int_distribution<int> nibble( 0, 15 );
    static const char                  hex[] = "0123456789abcdef";
    std::string                        key;

    for( int ii = 0; ii < 64; ++ii )    // 256 bits
        key += hex[nibble( rd )];

    s.claimed = true;
    s.key = key;
    return key;
}


bool SESSION_OWNER::Check( const std::string& aKey )
{
    const OWNER_STATE& s = ownerState();

    if( !s.claimed || aKey.empty() || aKey.size() != s.key.size() )
        return false;

    unsigned char diff = 0;

    for( size_t ii = 0; ii < aKey.size(); ++ii )
        diff |= (unsigned char) ( aKey[ii] ^ s.key[ii] );

    return diff == 0;
}


void SESSION_OWNER::ResetForTesting( bool aEnabled )
{
    OWNER_STATE& s = ownerState();
    s.read = true;
    s.enabled = aEnabled;
    s.claimed = false;
    s.key.clear();
}

} // namespace COEDIT
