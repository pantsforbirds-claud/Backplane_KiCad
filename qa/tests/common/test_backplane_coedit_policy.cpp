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
 * You should have received a copy of the GNU General Public License along
 * with this program.  If not, see <http://www.gnu.org/licenses/>.
 */

/**
 * Co-editing (docs/backplane/coedit.md, "Who may undo over the API"): which client may take back
 * which change with UndoAgentChange, and the session owner's one-time claim and key.
 *
 * Part of qa_common.  The rules are plain C++, so CI also builds this file alone against
 * common/backplane_coedit_policy.cpp (BACKPLANE_COEDIT_POLICY_STANDALONE, header-only Boost.Test)
 * on every release build, where qa_common is not built:
 *
 *   g++ -std=c++20 -DBACKPLANE_COEDIT_POLICY_STANDALONE -DKICOMMON_DLL -Iinclude \
 *       qa/tests/common/test_backplane_coedit_policy.cpp common/backplane_coedit_policy.cpp
 */

#ifdef BACKPLANE_COEDIT_POLICY_STANDALONE
#define BOOST_TEST_MODULE backplane_coedit_policy
#include <boost/test/included/unit_test.hpp>
#else
#include <boost/test/unit_test.hpp>
#endif

#include <backplane_coedit_policy.h>

#include <cstdlib>
#include <set>
#include <string>
#include <vector>

using namespace COEDIT;

namespace
{
UNDO_ENTRY change( uint64_t aSeq, const std::string& aActor, const std::string& aWhat = "" )
{
    UNDO_ENTRY e;
    e.seq = aSeq;
    e.actor = aActor;
    e.description = aWhat;
    return e;
}


UNDO_CALLER caller( const std::string& aActor, bool aOwner = false )
{
    UNDO_CALLER c;
    c.actor = aActor;
    c.sessionOwner = aOwner;
    return c;
}


bool allowed( const UNDO_CALLER& aCaller, const UNDO_ENTRY& aChange,
              const std::vector<UNDO_ENTRY>& aDeps = {} )
{
    return UndoRefusal( aCaller, aChange, aDeps ).empty();
}


bool contains( const std::string& aText, const std::string& aPart )
{
    return aText.find( aPart ) != std::string::npos;
}
} // namespace


BOOST_AUTO_TEST_SUITE( BackplaneCoeditPolicy )


BOOST_AUTO_TEST_CASE( OwnChangesOnly )
{
    BOOST_CHECK( allowed( caller( "agent:a" ), change( 7, "agent:a" ) ) );
    BOOST_CHECK( !allowed( caller( "agent:b" ), change( 7, "agent:a" ) ) );
    BOOST_CHECK( allowed( caller( "backplane-4242" ), change( 7, "backplane-4242" ) ) );
    BOOST_CHECK( allowed( caller( "api" ), change( 7, "api" ) ) );
    BOOST_CHECK( !allowed( caller( "api" ), change( 7, "agent:a" ) ) );

    // A host's per-call '#' suffix is the same actor; a different task is a different actor
    BOOST_CHECK( allowed( caller( "agent:a#2" ), change( 7, "agent:a" ) ) );
    BOOST_CHECK( allowed( caller( "agent:a" ), change( 7, "agent:a#9" ) ) );
    BOOST_CHECK( !allowed( caller( "agent:w3/t-1" ), change( 7, "agent:w3/t-2" ) ) );
    BOOST_CHECK( !allowed( caller( "agent:a" ), change( 7, "agent:ab" ) ) );
    BOOST_CHECK( !allowed( caller( "agent:ab" ), change( 7, "agent:a" ) ) );

    std::string why = UndoRefusal( caller( "agent:b" ), change( 7, "agent:a", "move U1" ), {} );
    BOOST_CHECK_MESSAGE( contains( why, "change 7" ) && contains( why, "move U1" )
                                 && contains( why, "'agent:a'" ) && contains( why, "'agent:b'" )
                                 && contains( why, "nothing undone" ),
                         why );
}


BOOST_AUTO_TEST_CASE( PersonOnlyInKiCad )
{
    // The person's change (actor "") never goes back over the API: not for a "person:" client
    // (whose actor is ""), an agent, or the session owner
    for( const UNDO_CALLER& c : { caller( "" ), caller( "agent:a" ), caller( "claud-kicad-web", true ),
                                  caller( "", true ) } )
    {
        std::string why = UndoRefusal( c, change( 3, "", "BOM: value" ), {} );
        BOOST_CHECK_MESSAGE( contains( why, "the person's" ) && contains( why, "in KiCad" ), why );
    }

    // ...nor does a "person:" client take back an agent's
    BOOST_CHECK( !allowed( caller( "" ), change( 4, "agent:a" ) ) );
}


BOOST_AUTO_TEST_CASE( SessionOwner )
{
    UNDO_CALLER owner = caller( "claud-kicad-web", true );

    BOOST_CHECK( allowed( owner, change( 5, "agent:a" ) ) );
    BOOST_CHECK( allowed( owner, change( 5, "claud-kicad-web" ) ) );       // its own
    BOOST_CHECK( !allowed( owner, change( 5, "backplane-4242" ) ) );       // not an agent
    BOOST_CHECK( !allowed( owner, change( 5, "kicad" ) ) );                // KiCad's load fixes
    BOOST_CHECK( !allowed( caller( "claud-kicad-web" ), change( 5, "agent:a" ) ) ); // the name alone
}


BOOST_AUTO_TEST_CASE( Dependents )
{
    // agent:a's change 10, then agent:b's 12 on the same items: a alone cannot take 10 back
    std::string why = UndoRefusal( caller( "agent:a" ), change( 10, "agent:a" ),
                                   { change( 12, "agent:b", "drag U1" ) } );
    BOOST_CHECK_MESSAGE( contains( why, "change 10 cannot be taken back alone" )
                                 && contains( why, "change 12 ('drag U1') by 'agent:b'" )
                                 && contains( why, "drag U1" ),
                         why );

    // its own newer change is fine
    BOOST_CHECK( allowed( caller( "agent:a" ), change( 10, "agent:a" ),
                          { change( 14, "agent:a#3" ), change( 12, "agent:a" ) } ) );

    // the owner takes an agent's dependent back with it...
    BOOST_CHECK( allowed( caller( "claud-kicad-web", true ), change( 10, "agent:a" ),
                          { change( 12, "agent:b" ) } ) );

    // ...but never the person's
    why = UndoRefusal( caller( "claud-kicad-web", true ), change( 10, "agent:a" ),
                       { change( 13, "agent:b" ), change( 12, "", "move R5" ) } );
    BOOST_CHECK_MESSAGE( contains( why, "the person's change 12" ) && contains( why, "move R5" ),
                         why );
    BOOST_CHECK( !allowed( caller( "agent:a" ), change( 10, "agent:a" ), { change( 12, "" ) } ) );
}


BOOST_AUTO_TEST_CASE( ActorIdentities )
{
    BOOST_CHECK_EQUAL( ActorIdentity( "agent:t1#4" ), "agent:t1" );
    BOOST_CHECK_EQUAL( ActorIdentity( "agent:t1" ), "agent:t1" );
    BOOST_CHECK_EQUAL( ActorIdentity( "" ), "" );
    BOOST_CHECK_EQUAL( ActorIdentity( "agent:w/t-1#a#b" ), "agent:w/t-1" );
}


BOOST_AUTO_TEST_CASE( OwnerClaimOnce )
{
    std::string error;

    SESSION_OWNER::ResetForTesting( false );
    BOOST_CHECK( !SESSION_OWNER::Enabled() );
    BOOST_CHECK( SESSION_OWNER::Claim( error ).empty() );
    BOOST_CHECK( contains( error, "BACKPLANE_COEDIT_OWNER=claim" ) );
    BOOST_CHECK( !SESSION_OWNER::Check( "" ) );

    SESSION_OWNER::ResetForTesting( true );
    BOOST_CHECK( !SESSION_OWNER::Check( "" ) );         // nothing claimed yet

    std::string key = SESSION_OWNER::Claim( error );
    BOOST_REQUIRE_EQUAL( key.size(), 64u );
    BOOST_CHECK( key.find_first_not_of( "0123456789abcdef" ) == std::string::npos );
    BOOST_CHECK( SESSION_OWNER::Check( key ) );

    error.clear();
    BOOST_CHECK( SESSION_OWNER::Claim( error ).empty() );   // never a second time
    BOOST_CHECK( contains( error, "claimed already" ) );
    BOOST_CHECK( SESSION_OWNER::Check( key ) );             // the first key still holds

    std::string wrong = key;
    wrong[17] = wrong[17] == 'a' ? 'b' : 'a';
    BOOST_CHECK( !SESSION_OWNER::Check( wrong ) );
    BOOST_CHECK( !SESSION_OWNER::Check( key.substr( 0, 63 ) ) );
    BOOST_CHECK( !SESSION_OWNER::Check( key + "0" ) );
    BOOST_CHECK( !SESSION_OWNER::Check( "" ) );

    // a fresh claim (another KiCad) gets another key
    SESSION_OWNER::ResetForTesting( true );
    std::string other = SESSION_OWNER::Claim( error );
    BOOST_CHECK( !other.empty() && other != key );
    BOOST_CHECK( !SESSION_OWNER::Check( key ) );

    SESSION_OWNER::ResetForTesting( false );
}


BOOST_AUTO_TEST_SUITE_END()
