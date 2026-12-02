#[macro_use]
extern crate lazy_static;
extern crate rand;
mod hlt;

use hlt::direction::Direction;
use hlt::game::Game;
use hlt::navi::Navi;
use std::collections::HashSet;

fn main() {
    let mut game = Game::new();
    let mut nav = Navi::new(game.map.width, game.map.height);
    let mut returning = HashSet::new();
    Game::ready("Harvester");
    loop {
        game.update_frame();
        nav.update_frame(&game);
        let me = &game.players[game.my_id.0];
        let mut commands = Vec::new();
        for id in &me.ship_ids {
            let ship = &game.ships[id];
            let home = &me.shipyard.position;
            let distance = game.map.calculate_distance(&ship.position, home);
            let local = game.map.at_entity(ship).halite;
            if distance == 0 {
                returning.remove(id);
            } else if ship.halite >= 650 || game.turn_number + distance + 12 >= game.constants.max_turns {
                returning.insert(*id);
            }
            let mut heading = Direction::Still;
            if returning.contains(id) && ship.halite >= local / game.constants.move_cost_ratio {
                heading = nav.naive_navigate(ship, home);
            } else if local < 100 || distance == 0 {
                let mut best = 0;
                for dir in Direction::get_all_cardinals() {
                    let pos = ship.position.directional_offset(dir);
                    let cell = game.map.at_position(&pos);
                    let resources = cell.halite+1;
                    if nav.is_safe(&pos) && resources > best {
                        best = resources;
                        heading = dir;
                    }
                }
                nav.mark_unsafe(&ship.position.directional_offset(heading), ship.id);
            }
            commands.push(ship.move_ship(heading));
        }
        if me.ship_ids.len() < 4 && game.turn_number < game.constants.max_turns/3
            && me.halite >= game.constants.ship_cost && nav.is_safe(&me.shipyard.position) {
            commands.push(me.shipyard.spawn());
        }
        Game::end_turn(&commands);
    }
}
