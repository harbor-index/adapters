open Td

(* Fill nearby planets first. Send surplus ships to pressure the nearest opponent. *)
let navigate state ship target gap =
  let x, y = Game.closest_point ship.s_entity target gap in
  Game.navigate state ship (Game.position_entity x y) 7 true 45 4. false false

let orders state =
  let claimed = Hashtbl.create 20 in
  let free p =
    p.num_docking_spots - List.length p.docked_ship_ids -
    (try Hashtbl.find claimed p.p_entity.id with Not_found -> 0) in
  let command ship =
    if ship.status <> `Undocked then None else
    let distance e = Game.calculate_distance_between ship.s_entity e -. e.radius in
    let planets = List.filter (fun p ->
      (p.p_entity.owner < 0 || p.p_entity.owner = state.my_id) && free p > 0) state.planets in
    let planets = List.sort (fun a b -> compare (distance a.p_entity) (distance b.p_entity)) planets in
    let enemies = List.filter (fun e -> e.s_entity.owner <> state.my_id) state.all_ships in
    let enemies = List.sort (fun a b -> compare (distance a.s_entity) (distance b.s_entity)) enemies in
    match planets, enemies with
    | p::_, _ when Game.can_dock ship p ->
        Hashtbl.replace claimed p.p_entity.id (p.num_docking_spots - List.length p.docked_ship_ids - free p + 1);
        Some (Game.cmd_dock ship p)
    | _, e::_ when distance e.s_entity < 26. -> navigate state ship e.s_entity 2.5
    | p::_, _ -> navigate state ship p.p_entity 1.5
    | [], e::_ -> navigate state ship e.s_entity 2.5
    | _ -> None in
  List.fold_left (fun cmds ship -> match command ship with Some c -> c::cmds | None -> cmds)
    [] (Game.get_me state).ships

let () =
  let state = Utility.init_state () in
  Game.init state "Nearest expansion" (fun _ -> ());
  while true do
    Game.update_map state;
    Game.send_command_queue (orders state)
  done
